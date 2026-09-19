"""Provider adapter primitives used by the offline experiment harness."""

from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


_CREDENTIAL_MARKERS = (
    "ANTHROPIC",
    "AWS_",
    "BEDROCK",
    "CLAUDE",
    "CODEX",
    "GROK",
    "OPENAI",
    "XAI_",
)

_USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "total_tokens",
)

PROVIDER_RECORD_PARSER_VERSION = "provider-record-v1"


class ProviderRecordError(ValueError):
    """Raised when a provider record cannot be qualified without inference."""


def _raw_bytes(payload: str | bytes) -> bytes:
    if isinstance(payload, bytes):
        return payload
    if isinstance(payload, str):
        return payload.encode("utf-8")
    raise ProviderRecordError("provider record must be text or bytes")


def _json_object(payload: str | bytes, provider: str) -> tuple[bytes, dict[str, Any]]:
    raw = _raw_bytes(payload)
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, ValueError) as exc:
        raise ProviderRecordError(f"{provider} record is not valid JSON") from exc
    if not isinstance(value, dict):
        raise ProviderRecordError(f"{provider} record must be a JSON object")
    return raw, value


def _reject_unknown(
    value: dict[str, Any], allowed: set[str], *, location: str
) -> None:
    unknown = sorted(set(value) - allowed)
    if unknown:
        raise ProviderRecordError(f"{location} has unknown fields: {unknown}")


def _token(value: Any, *, name: str, required: bool = False) -> int | None:
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ProviderRecordError(f"{name} token count must be a non-negative integer")
    return value


def _cost(value: Any, *, name: str) -> float | None:
    if value is None:
        return None
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
        or value < 0
    ):
        raise ProviderRecordError(f"{name} must be a non-negative number")
    return float(value)


def _identity(value: Any, *, name: str, required: bool = True) -> str | None:
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value:
        raise ProviderRecordError(f"{name} identity is missing or invalid")
    return value


def _normalized_record(
    *,
    raw: bytes,
    provider: str,
    model: str | None,
    provider_session_id: str,
    provider_request_id: str | None,
    terminal_status: str,
    text: str | None,
    usage: dict[str, int | None],
    reported_cost_usd: float | None,
) -> dict[str, Any]:
    _identity(provider_session_id, name=f"{provider} provider session")
    _identity(provider_request_id, name=f"{provider} provider request", required=False)
    if text is not None and not isinstance(text, str):
        raise ProviderRecordError(f"{provider} result text is invalid")
    if set(usage) != set(_USAGE_KEYS):
        raise ProviderRecordError(f"{provider} normalized usage is incomplete")
    reasoning = usage["reasoning_tokens"]
    output = usage["output_tokens"]
    if reasoning is not None and output is not None and reasoning > output:
        raise ProviderRecordError(f"{provider} reasoning tokens exceed output tokens")
    if provider in {"codex", "grok-cli"}:
        cached = usage["cache_read_tokens"]
        input_tokens = usage["input_tokens"]
        if cached is not None and input_tokens is not None and cached > input_tokens:
            raise ProviderRecordError(f"{provider} cache read exceeds input tokens")
    total = usage["total_tokens"]
    if total is not None and usage["input_tokens"] is not None and output is not None:
        if total != usage["input_tokens"] + output:
            raise ProviderRecordError(f"{provider} total token invariant failed")
    return {
        "provider": provider,
        "parser_version": PROVIDER_RECORD_PARSER_VERSION,
        "model": model,
        "provider_session_id": provider_session_id,
        "provider_request_id": provider_request_id,
        "terminal_status": terminal_status,
        "text": text,
        "usage": usage,
        "reported_cost_usd": reported_cost_usd,
        "raw_record_sha256": hashlib.sha256(raw).hexdigest(),
    }


def _reconcile_model_usage(
    *,
    provider: str,
    model_usage: dict[str, Any],
    aggregate_usage: dict[str, Any],
    reported_cost_usd: float | None,
) -> str:
    if len(model_usage) != 1:
        raise ProviderRecordError(
            f"{provider} modelUsage must identify exactly one billed model"
        )
    model, detail = next(iter(model_usage.items()))
    if not isinstance(model, str) or not model or not isinstance(detail, dict):
        raise ProviderRecordError(f"{provider} modelUsage identity is invalid")
    mappings = {
        "inputTokens": "input_tokens",
        "outputTokens": "output_tokens",
        "cacheReadInputTokens": (
            "cache_read_input_tokens"
            if "cache_read_input_tokens" in aggregate_usage
            else "cache_read_tokens"
        ),
        "cacheCreationInputTokens": "cache_creation_input_tokens",
    }
    for detail_key, aggregate_key in mappings.items():
        if detail_key not in detail or aggregate_key not in aggregate_usage:
            continue
        detail_value = _token(
            detail[detail_key], name=f"{provider} modelUsage {detail_key}", required=True
        )
        aggregate_value = _token(
            aggregate_usage[aggregate_key],
            name=f"{provider} aggregate {aggregate_key}",
            required=True,
        )
        if detail_value != aggregate_value:
            raise ProviderRecordError(
                f"{provider} aggregate and modelUsage token counts disagree"
            )
    if "costUSD" in detail:
        detail_cost = _cost(detail["costUSD"], name=f"{provider} modelUsage cost")
        if reported_cost_usd is not None and detail_cost != reported_cost_usd:
            raise ProviderRecordError(
                f"{provider} aggregate and modelUsage costs disagree"
            )
    return model


def parse_claude_record(payload: str | bytes) -> dict[str, Any]:
    """Normalize one terminal Claude Code JSON result without guessing fields."""
    raw, value = _json_object(payload, "claude")
    _reject_unknown(
        value,
        {
            "type",
            "subtype",
            "is_error",
            "duration_ms",
            "duration_api_ms",
            "num_turns",
            "result",
            "session_id",
            "total_cost_usd",
            "usage",
            "modelUsage",
            "permission_denials",
            "uuid",
            "structured_output",
        },
        location="claude record",
    )
    if value.get("type") != "result" or not isinstance(value.get("subtype"), str):
        raise ProviderRecordError("claude terminal result subtype is missing")
    if type(value.get("is_error")) is not bool:
        raise ProviderRecordError("claude terminal error status is invalid")
    succeeded = value["subtype"] == "success" and value["is_error"] is False
    if value["subtype"] == "success" and value["is_error"] is not False:
        raise ProviderRecordError("claude terminal status is contradictory")
    if succeeded and not isinstance(value.get("result"), str):
        raise ProviderRecordError("claude successful result text is missing")
    usage = value.get("usage")
    if succeeded and not isinstance(usage, dict):
        raise ProviderRecordError("claude usage is missing")
    if usage is None:
        usage = {}
    if not isinstance(usage, dict):
        raise ProviderRecordError("claude usage must be an object")
    _reject_unknown(
        usage,
        {
            "input_tokens",
            "output_tokens",
            "cache_read_input_tokens",
            "cache_creation_input_tokens",
            "cache_creation",
            "output_tokens_details",
            "server_tool_use",
            "service_tier",
        },
        location="claude usage",
    )
    output_details = usage.get("output_tokens_details") or {}
    if not isinstance(output_details, dict):
        raise ProviderRecordError("claude output token details must be an object")
    _reject_unknown(
        output_details, {"thinking_tokens"}, location="claude output token details"
    )
    model_usage = value.get("modelUsage")
    if succeeded and not isinstance(model_usage, dict):
        raise ProviderRecordError("claude modelUsage is missing")
    reported_cost = _cost(value.get("total_cost_usd"), name="claude reported cost")
    model = None
    if model_usage is not None:
        if not isinstance(model_usage, dict):
            raise ProviderRecordError("claude modelUsage must be an object")
        model = _reconcile_model_usage(
            provider="claude",
            model_usage=model_usage,
            aggregate_usage=usage,
            reported_cost_usd=reported_cost,
        )
    return _normalized_record(
        raw=raw,
        provider="claude",
        model=model,
        provider_session_id=_identity(value.get("session_id"), name="claude session"),
        provider_request_id=None,
        terminal_status="success" if succeeded else str(value["subtype"]),
        text=value.get("result"),
        usage={
            "input_tokens": _token(
                usage.get("input_tokens"), name="claude input", required=succeeded
            ),
            "output_tokens": _token(
                usage.get("output_tokens"), name="claude output", required=succeeded
            ),
            "cache_read_tokens": _token(
                usage.get("cache_read_input_tokens"), name="claude cache read"
            ),
            "cache_write_tokens": _token(
                usage.get("cache_creation_input_tokens"), name="claude cache write"
            ),
            "reasoning_tokens": _token(
                output_details.get("thinking_tokens"), name="claude reasoning"
            ),
            "total_tokens": None,
        },
        reported_cost_usd=reported_cost,
    )


def parse_codex_record(payload: str | bytes) -> dict[str, Any]:
    """Normalize one Codex exec JSONL stream and its single terminal event."""
    raw = _raw_bytes(payload)
    events: list[dict[str, Any]] = []
    for line_number, line in enumerate(raw.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (UnicodeDecodeError, ValueError) as exc:
            raise ProviderRecordError(
                f"codex JSONL line {line_number} is invalid"
            ) from exc
        if not isinstance(event, dict):
            raise ProviderRecordError(f"codex JSONL line {line_number} is not an object")
        events.append(event)
    started = [event for event in events if event.get("type") == "thread.started"]
    terminal_events = [
        event
        for event in events
        if event.get("type") in {"turn.completed", "turn.failed"}
    ]
    if len(started) != 1 or len(terminal_events) != 1:
        raise ProviderRecordError(
            "codex record requires one thread.started and one terminal turn event"
        )
    start = started[0]
    terminal = terminal_events[0]
    terminal_index = events.index(terminal)
    if terminal_index != len(events) - 1:
        raise ProviderRecordError("codex record has events after its terminal event")
    _reject_unknown(start, {"type", "thread_id"}, location="codex thread.started")
    terminal_type = terminal["type"]
    _reject_unknown(
        terminal,
        {"type", "usage", "error"},
        location=f"codex {terminal_type}",
    )
    usage = terminal.get("usage")
    if terminal_type == "turn.completed" and not isinstance(usage, dict):
        raise ProviderRecordError("codex terminal usage is missing")
    if usage is None:
        usage = {}
    if not isinstance(usage, dict):
        raise ProviderRecordError("codex terminal usage must be an object")
    _reject_unknown(
        usage,
        {
            "input_tokens",
            "cached_input_tokens",
            "cache_write_input_tokens",
            "output_tokens",
            "reasoning_output_tokens",
            "total_tokens",
        },
        location="codex usage",
    )
    messages = [
        event.get("item", {}).get("text")
        for event in events
        if event.get("type") == "item.completed"
        and isinstance(event.get("item"), dict)
        and event["item"].get("type") == "agent_message"
    ]
    text_value = "\n".join(message for message in messages if isinstance(message, str))
    if terminal_type == "turn.completed" and not text_value:
        raise ProviderRecordError("codex result text is missing")
    failed_types = {
        str(event.get("type"))
        for event in events
        if event.get("type") == "error"
        or (
            event.get("type") == "item.completed"
            and isinstance(event.get("item"), dict)
            and event["item"].get("type") == "error"
        )
    }
    if failed_types:
        raise ProviderRecordError(f"codex record contains failure events: {failed_types}")
    return _normalized_record(
        raw=raw,
        provider="codex",
        model=None,
        provider_session_id=_identity(start.get("thread_id"), name="codex thread"),
        provider_request_id=None,
        terminal_status="completed" if terminal_type == "turn.completed" else "failed",
        text=text_value or None,
        usage={
            "input_tokens": _token(
                usage.get("input_tokens"),
                name="codex input",
                required=terminal_type == "turn.completed",
            ),
            "output_tokens": _token(
                usage.get("output_tokens"),
                name="codex output",
                required=terminal_type == "turn.completed",
            ),
            "cache_read_tokens": _token(
                usage.get("cached_input_tokens"), name="codex cache read"
            ),
            "cache_write_tokens": _token(
                usage.get("cache_write_input_tokens"), name="codex cache write"
            ),
            "reasoning_tokens": _token(
                usage.get("reasoning_output_tokens"), name="codex reasoning"
            ),
            "total_tokens": _token(
                usage.get("total_tokens"), name="codex total"
            ),
        },
        reported_cost_usd=None,
    )


def parse_grok_record(payload: str | bytes) -> dict[str, Any]:
    """Normalize the Grok CLI terminal envelope, not a raw Bedrock response."""
    raw, value = _json_object(payload, "grok-cli")
    _reject_unknown(
        value,
        {
            "text",
            "stopReason",
            "sessionId",
            "num_turns",
            "total_cost_usd",
            "modelUsage",
            "requestId",
            "usage",
        },
        location="grok-cli record",
    )
    if not isinstance(value.get("stopReason"), str) or not value["stopReason"]:
        raise ProviderRecordError("grok-cli terminal stopReason is missing")
    succeeded = value["stopReason"] == "end_turn"
    usage = value.get("usage")
    if succeeded and not isinstance(usage, dict):
        raise ProviderRecordError("grok-cli usage is missing")
    if usage is None:
        usage = {}
    if not isinstance(usage, dict):
        raise ProviderRecordError("grok-cli usage must be an object")
    _reject_unknown(
        usage,
        {
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_read_input_tokens",
            "cache_write_tokens",
            "reasoning_tokens",
            "total_tokens",
        },
        location="grok-cli usage",
    )
    model_usage = value.get("modelUsage")
    if succeeded and not isinstance(model_usage, dict):
        raise ProviderRecordError("grok-cli modelUsage is missing")
    reported_cost = _cost(value.get("total_cost_usd"), name="grok-cli reported cost")
    model = None
    if model_usage is not None:
        if not isinstance(model_usage, dict):
            raise ProviderRecordError("grok-cli modelUsage must be an object")
        model = _reconcile_model_usage(
            provider="grok-cli",
            model_usage=model_usage,
            aggregate_usage=usage,
            reported_cost_usd=reported_cost,
        )
    return _normalized_record(
        raw=raw,
        provider="grok-cli",
        model=model,
        provider_session_id=_identity(
            value.get("sessionId"), name="grok-cli session"
        ),
        provider_request_id=_identity(
            value.get("requestId"), name="grok-cli request", required=False
        ),
        terminal_status=str(value["stopReason"]),
        text=value.get("text"),
        usage={
            "input_tokens": _token(
                usage.get("input_tokens"), name="grok-cli input", required=succeeded
            ),
            "output_tokens": _token(
                usage.get("output_tokens"), name="grok-cli output", required=succeeded
            ),
            "cache_read_tokens": _token(
                usage.get("cache_read_tokens", usage.get("cache_read_input_tokens")),
                name="grok-cli cache read",
            ),
            "cache_write_tokens": _token(
                usage.get("cache_write_tokens"), name="grok-cli cache write"
            ),
            "reasoning_tokens": _token(
                usage.get("reasoning_tokens"), name="grok-cli reasoning"
            ),
            "total_tokens": _token(
                usage.get("total_tokens"), name="grok-cli total"
            ),
        },
        reported_cost_usd=reported_cost,
    )


def replay_provider_record(
    provider: str, record_path: Path, *, expected_sha256: str
) -> dict[str, Any]:
    """Replay a captured provider record without provider discovery or execution."""
    parsers = {
        "claude": parse_claude_record,
        "codex": parse_codex_record,
        "grok-cli": parse_grok_record,
    }
    parser = parsers.get(provider)
    if parser is None:
        raise ProviderRecordError(f"unregistered provider: {provider}")
    try:
        raw = Path(record_path).read_bytes()
    except OSError as exc:
        raise ProviderRecordError(f"cannot read provider record: {record_path}") from exc
    actual_sha256 = hashlib.sha256(raw).hexdigest()
    if actual_sha256 != expected_sha256:
        raise ProviderRecordError(
            "provider record integrity mismatch: "
            f"expected {expected_sha256}, got {actual_sha256}"
        )
    try:
        result = parser(raw)
    except ProviderRecordError as exc:
        raise ProviderRecordError(f"{provider} provider record rejected: {exc}") from exc
    if result["provider"] != provider:
        raise ProviderRecordError("provider record identity mismatch")
    return result


def qualify_adapter_records(
    qualification: dict[str, Any], *, manifest_path: Path
) -> dict[str, Any]:
    """Replay every frozen fixture and report observed identity limitations."""
    if qualification.get("parser_version") != PROVIDER_RECORD_PARSER_VERSION:
        raise ProviderRecordError("adapter qualification parser version mismatch")
    parser_sha256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if qualification.get("parser_sha256") != parser_sha256:
        raise ProviderRecordError("adapter qualification parser digest mismatch")
    required = qualification.get("required_providers")
    providers = qualification.get("providers")
    if not isinstance(required, list) or not isinstance(providers, dict):
        raise ProviderRecordError("adapter qualification provider set is invalid")
    results: dict[str, Any] = {}
    for provider in required:
        entry = providers.get(provider)
        if not isinstance(entry, dict):
            raise ProviderRecordError(f"{provider} adapter qualification is missing")
        fixture = entry.get("fixture")
        digest = entry.get("fixture_sha256")
        if not isinstance(fixture, str) or not isinstance(digest, str):
            raise ProviderRecordError(f"{provider} fixture identity is incomplete")
        record = replay_provider_record(
            provider,
            (manifest_path.parent / fixture).resolve(),
            expected_sha256=digest,
        )
        results[provider] = {
            "raw_record_sha256": record["raw_record_sha256"],
            "parser_version": record["parser_version"],
            "model": record["model"],
            "provider_session_id": record["provider_session_id"],
            "provider_request_id": record["provider_request_id"],
            "terminal_status": record["terminal_status"],
        }
    return {
        "qualification_version": qualification.get("version"),
        "parser_version": PROVIDER_RECORD_PARSER_VERSION,
        "parser_sha256": parser_sha256,
        "paid_run_ready": False,
        "providers": results,
    }


def assert_paid_run_ready(
    corpus: dict[str, Any],
    scorer: dict[str, Any],
    pricing: dict[str, Any],
    adapter_qualification: dict[str, Any],
) -> None:
    """Fail closed unless every independently frozen paid-run gate is open."""
    for name, manifest in (
        ("corpus", corpus),
        ("scorer", scorer),
        ("pricing", pricing),
        ("adapter qualification", adapter_qualification),
    ):
        if manifest.get("paid_run_ready") is not True:
            raise ProviderRecordError(f"{name} is not paid-run ready")
    sources = pricing.get("pricing_sources")
    if not isinstance(sources, list) or not sources:
        raise ProviderRecordError("pricing source provenance is missing")
    for source in sources:
        if not isinstance(source, dict) or not all(
            isinstance(source.get(field), str) and source[field]
            for field in ("provider", "source_url", "accessed_at")
        ):
            raise ProviderRecordError("pricing source provenance is incomplete")
    required = adapter_qualification.get("required_providers")
    providers = adapter_qualification.get("providers")
    if not isinstance(required, list) or not required or not isinstance(providers, dict):
        raise ProviderRecordError("adapter qualification provider set is incomplete")
    for provider in required:
        qualification = providers.get(provider)
        if not isinstance(qualification, dict):
            raise ProviderRecordError(f"{provider} adapter qualification is missing")
        if qualification.get("record_replay_passed") is not True:
            raise ProviderRecordError(
                f"{provider} adapter record replay qualification failed"
            )
        if qualification.get("canary_passed") is not True:
            raise ProviderRecordError(f"{provider} adapter canary qualification failed")


def scrubbed_provider_environment() -> dict[str, str]:
    """Return a minimal environment without cloud or provider credentials."""
    allowed = {"LANG", "LC_ALL", "PATH", "SYSTEMROOT", "TMPDIR"}
    return {
        key: value
        for key, value in os.environ.items()
        if key in allowed
        and not any(marker in key.upper() for marker in _CREDENTIAL_MARKERS)
    }


def invoke_fake_provider(
    executable: Path,
    *,
    expected_sha256: str,
    stage: str,
    attempt: int,
    model: str,
    request_path: Path,
    invocation_log: Path,
) -> dict[str, Any]:
    """Invoke exactly one pinned fake provider, with no discovery or fallback."""
    provider = executable.resolve()
    if not provider.is_file():
        raise ValueError(f"fake provider executable not found: {provider}")
    actual_sha256 = hashlib.sha256(provider.read_bytes()).hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError(
            "fake provider integrity sha256 mismatch: "
            f"expected {expected_sha256}, got {actual_sha256}"
        )
    completed = subprocess.run(
        [
            sys.executable,
            str(provider),
            "--stage",
            stage,
            "--attempt",
            str(attempt),
            "--model",
            model,
            "--request",
            str(request_path.resolve()),
            "--invocation-log",
            str(invocation_log.resolve()),
        ],
        env=scrubbed_provider_environment(),
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if completed.returncode != 0:
        raise ValueError(
            f"fake provider failed with exit {completed.returncode}: "
            f"{completed.stderr.strip()}"
        )
    try:
        response = json.loads(completed.stdout)
    except ValueError as exc:
        raise ValueError("fake provider returned invalid JSON") from exc
    required = {
        "provider",
        "model",
        "model_version",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "wall_clock_ms",
        "status",
        "result",
    }
    missing = sorted(required - set(response))
    if missing:
        raise ValueError(f"fake provider response missing fields: {missing}")
    if response["provider"] != "fake" or response["model"] != model:
        raise ValueError("fake provider response identity mismatch")
    return response
