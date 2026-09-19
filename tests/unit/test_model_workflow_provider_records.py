"""Contract tests for offline provider record and replay qualification."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any, Callable

import pytest

from claude_ctx_py.experiment.manifests import load_and_verify_manifest
from claude_ctx_py.experiment.providers import (
    ProviderRecordError,
    assert_paid_run_ready,
    parse_claude_record,
    parse_codex_record,
    parse_grok_record,
    qualify_adapter_records,
    replay_provider_record,
    scrubbed_provider_environment,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "tests/fixtures/model_workflow_providers"
CORPUS_V2 = REPO_ROOT / "data/model-workflow-experiment/corpus-v2.json"
SCORER_V2 = REPO_ROOT / "data/model-workflow-experiment/scorer-v2.json"
PRICING_API = (
    REPO_ROOT / "data/model-workflow-experiment/pricing-api-equivalent-v1.json"
)
ADAPTER_QUALIFICATION = (
    REPO_ROOT / "data/model-workflow-experiment/adapter-qualification-v1.json"
)

USAGE_KEYS = {
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_tokens",
    "total_tokens",
}


def _fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("provider", "fixture_name", "parser", "expected"),
    [
        (
            "claude",
            "claude-complete.json",
            parse_claude_record,
            {
                "parser_version": "provider-record-v1",
                "model": "claude-sonnet-4-5-20250929",
                "provider_session_id": "claude-fixture-run-001",
                "provider_request_id": None,
                "terminal_status": "success",
                "text": "Synthetic Claude verification result.",
                "reported_cost_usd": 0.001234,
                "usage": {
                    "input_tokens": 110,
                    "output_tokens": 40,
                    "cache_read_tokens": 30,
                    "cache_write_tokens": 20,
                    "reasoning_tokens": 7,
                    "total_tokens": None,
                },
            },
        ),
        (
            "codex",
            "codex-complete.jsonl",
            parse_codex_record,
            {
                "parser_version": "provider-record-v1",
                "model": None,
                "provider_session_id": "codex-fixture-run-001",
                "provider_request_id": None,
                "terminal_status": "completed",
                "text": "Synthetic Codex verification result.",
                "reported_cost_usd": None,
                "usage": {
                    "input_tokens": 210,
                    "output_tokens": 50,
                    "cache_read_tokens": 100,
                    "cache_write_tokens": 15,
                    "reasoning_tokens": 13,
                    "total_tokens": None,
                },
            },
        ),
        (
            "grok-cli",
            "grok-complete.json",
            parse_grok_record,
            {
                "parser_version": "provider-record-v1",
                "model": "xai.grok-4.6",
                "provider_session_id": "grok-fixture-run-001",
                "provider_request_id": "grok-fixture-request-001",
                "terminal_status": "end_turn",
                "text": "Synthetic Grok verification result.",
                "reported_cost_usd": 0.00091,
                "usage": {
                    "input_tokens": 310,
                    "output_tokens": 60,
                    "cache_read_tokens": 100,
                    "cache_write_tokens": None,
                    "reasoning_tokens": None,
                    "total_tokens": 370,
                },
            },
        ),
    ],
)
def test_complete_provider_fixture_normalizes_without_inventing_usage(
    provider: str,
    fixture_name: str,
    parser: Callable[[str | bytes], dict[str, Any]],
    expected: dict[str, Any],
) -> None:
    payload = _fixture(fixture_name)

    result = parser(payload)

    assert result == {
        "provider": provider,
        **expected,
        "raw_record_sha256": hashlib.sha256(payload).hexdigest(),
    }
    assert set(result["usage"]) == USAGE_KEYS
    assert all(
        value is None or type(value) is int for value in result["usage"].values()
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("fixture_name", "parser"),
    [
        ("claude-complete.json", parse_claude_record),
        ("codex-complete.jsonl", parse_codex_record),
        ("grok-complete.json", parse_grok_record),
    ],
)
def test_provider_parsers_accept_text_and_bytes_without_changing_identity(
    fixture_name: str,
    parser: Callable[[str | bytes], dict[str, Any]],
) -> None:
    payload = _fixture(fixture_name)

    assert parser(payload.decode("utf-8")) == parser(payload)


@pytest.mark.unit
@pytest.mark.parametrize("payload", [b"{not-json", b"[]", b"null"])
def test_json_provider_parsers_reject_malformed_or_wrong_shape(payload: bytes) -> None:
    with pytest.raises(ProviderRecordError):
        parse_claude_record(payload)
    with pytest.raises(ProviderRecordError):
        parse_grok_record(payload)


@pytest.mark.unit
def test_claude_record_requires_result_and_usage_and_retains_failed_status() -> None:
    payload = json.loads(_fixture("claude-complete.json"))
    del payload["result"]
    with pytest.raises(ProviderRecordError, match="result"):
        parse_claude_record(json.dumps(payload))

    payload = json.loads(_fixture("claude-complete.json"))
    del payload["usage"]
    with pytest.raises(ProviderRecordError, match="usage"):
        parse_claude_record(json.dumps(payload))

    payload = json.loads(_fixture("claude-complete.json"))
    payload["subtype"] = "error_max_turns"
    payload["is_error"] = True
    failed = parse_claude_record(json.dumps(payload))
    assert failed["terminal_status"] == "error_max_turns"
    assert failed["usage"]["input_tokens"] == 110
    assert failed["reported_cost_usd"] == pytest.approx(0.001234)


@pytest.mark.unit
def test_claude_record_requires_exactly_one_model_identity() -> None:
    payload = json.loads(_fixture("claude-complete.json"))
    payload["modelUsage"] = {}
    with pytest.raises(ProviderRecordError, match="model|identity"):
        parse_claude_record(json.dumps(payload))

    payload = json.loads(_fixture("claude-complete.json"))
    payload["modelUsage"]["claude-opus-4-1-20250805"] = copy.deepcopy(
        next(iter(payload["modelUsage"].values()))
    )
    with pytest.raises(ProviderRecordError, match="model|identity|multiple"):
        parse_claude_record(json.dumps(payload))


@pytest.mark.unit
def test_codex_record_requires_exactly_one_terminal_event() -> None:
    lines = _fixture("codex-complete.jsonl").decode("utf-8").splitlines()
    nonterminal = "\n".join(lines[:-1]) + "\n"
    duplicate_terminal = "\n".join([*lines, lines[-1]]) + "\n"

    with pytest.raises(ProviderRecordError, match="turn.completed|terminal"):
        parse_codex_record(nonterminal)
    with pytest.raises(ProviderRecordError, match="turn.completed|terminal"):
        parse_codex_record(duplicate_terminal)


@pytest.mark.unit
def test_codex_record_rejects_malformed_event_and_missing_usage() -> None:
    payload = _fixture("codex-complete.jsonl").decode("utf-8")
    with pytest.raises(ProviderRecordError, match="JSON|event|record"):
        parse_codex_record(payload + "{not-json}\n")

    events = [json.loads(line) for line in payload.splitlines()]
    del events[-1]["usage"]
    with pytest.raises(ProviderRecordError, match="usage"):
        parse_codex_record("\n".join(json.dumps(event) for event in events))


@pytest.mark.unit
def test_codex_record_rejects_invented_identity_fields() -> None:
    events = [
        json.loads(line)
        for line in _fixture("codex-complete.jsonl").decode("utf-8").splitlines()
    ]
    events[0]["model"] = "invented-model-not-reported-by-codex"
    with pytest.raises(ProviderRecordError, match="unknown|model"):
        parse_codex_record("\n".join(json.dumps(event) for event in events))

    del events[0]["model"]
    events[-1]["thread_id"] = events[0]["thread_id"]
    with pytest.raises(ProviderRecordError, match="unknown|thread"):
        parse_codex_record("\n".join(json.dumps(event) for event in events))


@pytest.mark.unit
def test_grok_record_retains_non_success_terminal_usage_and_requires_usage() -> None:
    payload = json.loads(_fixture("grok-complete.json"))
    payload["stopReason"] = "max_tokens"
    failed = parse_grok_record(json.dumps(payload))
    assert failed["terminal_status"] == "max_tokens"
    assert failed["usage"]["input_tokens"] == 310
    assert failed["reported_cost_usd"] == pytest.approx(0.00091)

    payload = json.loads(_fixture("grok-complete.json"))
    del payload["usage"]
    with pytest.raises(ProviderRecordError, match="usage"):
        parse_grok_record(json.dumps(payload))


@pytest.mark.unit
def test_grok_record_uses_reported_request_and_model_usage_identity() -> None:
    payload = json.loads(_fixture("grok-complete.json"))
    payload["model"] = "invented-top-level-model"
    with pytest.raises(ProviderRecordError, match="unknown|model"):
        parse_grok_record(json.dumps(payload))

    payload = json.loads(_fixture("grok-complete.json"))
    payload["modelUsage"] = {}
    with pytest.raises(ProviderRecordError, match="model|identity"):
        parse_grok_record(json.dumps(payload))

    payload = json.loads(_fixture("grok-complete.json"))
    payload["modelUsage"]["different-model"] = copy.deepcopy(
        next(iter(payload["modelUsage"].values()))
    )
    with pytest.raises(ProviderRecordError, match="model|identity|multiple"):
        parse_grok_record(json.dumps(payload))

    payload = json.loads(_fixture("grok-complete.json"))
    payload["requestId"] = True
    with pytest.raises(ProviderRecordError, match="request|identity"):
        parse_grok_record(json.dumps(payload))

    payload = json.loads(_fixture("grok-complete.json"))
    detail = next(iter(payload["modelUsage"].values()))
    detail["inputTokens"] += 1
    with pytest.raises(ProviderRecordError, match="disagree"):
        parse_grok_record(json.dumps(payload))


@pytest.mark.unit
def test_provider_records_reject_nonfinite_cost_and_invalid_token_invariants() -> None:
    claude = json.loads(_fixture("claude-complete.json"))
    claude["total_cost_usd"] = float("nan")
    with pytest.raises(ProviderRecordError, match="cost|number"):
        parse_claude_record(json.dumps(claude))

    codex = [
        json.loads(line)
        for line in _fixture("codex-complete.jsonl").decode("utf-8").splitlines()
    ]
    codex[-1]["usage"]["cached_input_tokens"] = 211
    with pytest.raises(ProviderRecordError, match="cache read|input"):
        parse_codex_record("\n".join(json.dumps(event) for event in codex))


@pytest.mark.unit
def test_codex_failed_terminal_retains_available_usage() -> None:
    events = [
        json.loads(line)
        for line in _fixture("codex-complete.jsonl").decode("utf-8").splitlines()
    ]
    events[-1] = {
        "type": "turn.failed",
        "error": {"message": "synthetic failure"},
        "usage": events[-1]["usage"],
    }

    result = parse_codex_record("\n".join(json.dumps(event) for event in events))

    assert result["terminal_status"] == "failed"
    assert result["usage"]["input_tokens"] == 210


@pytest.mark.unit
def test_codex_rejects_events_after_terminal() -> None:
    payload = _fixture("codex-complete.jsonl").decode("utf-8")

    with pytest.raises(ProviderRecordError, match="after.*terminal"):
        parse_codex_record(payload + '{"type":"turn.started"}\n')


@pytest.mark.unit
@pytest.mark.parametrize(
    ("fixture_name", "parser", "is_jsonl"),
    [
        ("claude-complete.json", parse_claude_record, False),
        ("codex-complete.jsonl", parse_codex_record, True),
        ("grok-complete.json", parse_grok_record, False),
    ],
)
def test_provider_records_reject_unknown_fields(
    fixture_name: str,
    parser: Callable[[str | bytes], dict[str, Any]],
    is_jsonl: bool,
) -> None:
    raw = _fixture(fixture_name).decode("utf-8")
    if is_jsonl:
        events = [json.loads(line) for line in raw.splitlines()]
        events[-1]["unexpected_field"] = "must fail closed"
        changed = "\n".join(json.dumps(event) for event in events)
    else:
        payload = json.loads(raw)
        payload["unexpected_field"] = "must fail closed"
        changed = json.dumps(payload)

    with pytest.raises(ProviderRecordError, match="unknown|unexpected"):
        parser(changed)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("fixture_name", "parser", "is_jsonl"),
    [
        ("claude-complete.json", parse_claude_record, False),
        ("codex-complete.jsonl", parse_codex_record, True),
        ("grok-complete.json", parse_grok_record, False),
    ],
)
def test_provider_usage_rejects_unknown_fields(
    fixture_name: str,
    parser: Callable[[str | bytes], dict[str, Any]],
    is_jsonl: bool,
) -> None:
    raw = _fixture(fixture_name).decode("utf-8")
    if is_jsonl:
        events = [json.loads(line) for line in raw.splitlines()]
        events[-1]["usage"]["invented_token_category"] = 9
        changed = "\n".join(json.dumps(event) for event in events)
    else:
        payload = json.loads(raw)
        payload["usage"]["invented_token_category"] = 9
        changed = json.dumps(payload)

    with pytest.raises(ProviderRecordError, match="unknown|unexpected|usage"):
        parser(changed)


@pytest.mark.unit
@pytest.mark.parametrize("bad_value", [-1, True, 1.5, "10"])
@pytest.mark.parametrize(
    ("fixture_name", "parser", "usage_key", "is_jsonl"),
    [
        ("claude-complete.json", parse_claude_record, "input_tokens", False),
        ("codex-complete.jsonl", parse_codex_record, "input_tokens", True),
        ("grok-complete.json", parse_grok_record, "input_tokens", False),
    ],
)
def test_provider_records_reject_invalid_token_counts(
    fixture_name: str,
    parser: Callable[[str | bytes], dict[str, Any]],
    usage_key: str,
    is_jsonl: bool,
    bad_value: object,
) -> None:
    raw = _fixture(fixture_name).decode("utf-8")
    if is_jsonl:
        events = [json.loads(line) for line in raw.splitlines()]
        events[-1]["usage"][usage_key] = bad_value
        changed = "\n".join(json.dumps(event) for event in events)
    else:
        payload = json.loads(raw)
        payload["usage"][usage_key] = bad_value
        changed = json.dumps(payload)

    with pytest.raises(ProviderRecordError, match="token|integer|usage"):
        parser(changed)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("provider", "fixture_name"),
    [
        ("claude", "claude-complete.json"),
        ("codex", "codex-complete.jsonl"),
        ("grok-cli", "grok-complete.json"),
    ],
)
def test_replay_uses_only_the_record_and_never_provider_binaries(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    fixture_name: str,
) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    tripwire = tmp_path / "provider-binary-was-invoked"
    for binary in ("claude", "codex", "grok"):
        executable = fake_bin / binary
        executable.write_text(
            "#!/bin/sh\n" f"touch '{tripwire}'\n" "exit 97\n",
            encoding="utf-8",
        )
        executable.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin))

    record = FIXTURES / fixture_name
    result = replay_provider_record(
        provider, record, expected_sha256=hashlib.sha256(record.read_bytes()).hexdigest()
    )

    assert result["provider"] == provider
    assert not tripwire.exists()


@pytest.mark.unit
def test_replay_rejects_provider_identity_mismatch_and_unknown_provider() -> None:
    with pytest.raises(ProviderRecordError, match="provider|identity|unknown"):
        record = FIXTURES / "claude-complete.json"
        replay_provider_record(
            "grok-cli",
            record,
            expected_sha256=hashlib.sha256(record.read_bytes()).hexdigest(),
        )
    with pytest.raises(ProviderRecordError, match="provider"):
        replay_provider_record(
            "unregistered", FIXTURES / "claude-complete.json", expected_sha256="0" * 64
        )


@pytest.mark.unit
def test_replay_requires_the_capture_time_record_digest(tmp_path: Path) -> None:
    source = FIXTURES / "claude-complete.json"
    record = tmp_path / source.name
    record.write_bytes(source.read_bytes())
    captured_digest = hashlib.sha256(record.read_bytes()).hexdigest()
    record.write_bytes(record.read_bytes() + b"\n")

    with pytest.raises(ProviderRecordError, match="integrity|sha256|digest"):
        replay_provider_record("claude", record, expected_sha256=captured_digest)


@pytest.mark.unit
def test_provider_environment_scrubs_credentials_and_identity_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secrets = {
        "ANTHROPIC_API_KEY": "secret",
        "CLAUDE_CODE_OAUTH_TOKEN": "secret",
        "AWS_ACCESS_KEY_ID": "secret",
        "AWS_SECRET_ACCESS_KEY": "secret",
        "AWS_SESSION_TOKEN": "secret",
        "AWS_PROFILE": "secret-profile",
        "BEDROCK_API_KEY": "secret",
        "OPENAI_API_KEY": "secret",
        "CODEX_HOME": "/secret/codex-home",
        "GROK_API_KEY": "secret",
        "XAI_API_KEY": "secret",
        "HOME": "/secret/home",
        "SSH_AUTH_SOCK": "/secret/agent.sock",
    }
    for key, value in secrets.items():
        monkeypatch.setenv(key, value)
    for key in ("LC_ALL", "PYTHONPATH", "SYSTEMROOT", "TMPDIR"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PATH", "/usr/bin")
    monkeypatch.setenv("LANG", "C.UTF-8")

    environment = scrubbed_provider_environment()

    assert environment == {"LANG": "C.UTF-8", "PATH": "/usr/bin"}


def _paid_ready_inputs() -> tuple[
    dict[str, Any], dict[str, Any], dict[str, Any], dict[str, Any]
]:
    corpus = {"paid_run_ready": True}
    scorer = {"paid_run_ready": True}
    pricing = {
        "paid_run_ready": True,
        "pricing_sources": [
            {
                "provider": "claude",
                "source_url": "https://example.invalid/pricing",
                "accessed_at": "2026-09-19T12:00:00Z",
            }
        ],
    }
    qualification = {
        "paid_run_ready": True,
        "required_providers": ["claude", "codex", "grok-cli"],
        "providers": {
            provider: {"record_replay_passed": True, "canary_passed": True}
            for provider in ("claude", "codex", "grok-cli")
        },
    }
    return corpus, scorer, pricing, qualification


@pytest.mark.unit
def test_current_frozen_manifests_refuse_paid_execution() -> None:
    corpus = load_and_verify_manifest(CORPUS_V2)
    scorer = load_and_verify_manifest(SCORER_V2)
    pricing = load_and_verify_manifest(PRICING_API)
    qualification = load_and_verify_manifest(ADAPTER_QUALIFICATION)

    with pytest.raises(ProviderRecordError, match="paid|ready|pricing"):
        assert_paid_run_ready(corpus, scorer, pricing, qualification)


@pytest.mark.unit
def test_frozen_adapter_qualification_replays_offline_and_stays_closed() -> None:
    qualification = load_and_verify_manifest(ADAPTER_QUALIFICATION)

    result = qualify_adapter_records(
        qualification, manifest_path=ADAPTER_QUALIFICATION
    )

    assert result["paid_run_ready"] is False
    assert result["providers"]["codex"]["model"] is None
    assert result["providers"]["grok-cli"]["provider_request_id"]


@pytest.mark.unit
def test_paid_execution_gate_requires_exact_true_and_complete_qualification() -> None:
    inputs = _paid_ready_inputs()
    assert_paid_run_ready(*inputs)

    for index, field in ((0, "paid_run_ready"), (1, "paid_run_ready")):
        changed = list(copy.deepcopy(inputs))
        changed[index][field] = 1
        with pytest.raises(ProviderRecordError, match="paid|ready"):
            assert_paid_run_ready(*changed)

    changed = list(copy.deepcopy(inputs))
    changed[2]["pricing_sources"] = []
    with pytest.raises(ProviderRecordError, match="pricing|source|provenance"):
        assert_paid_run_ready(*changed)

    changed = list(copy.deepcopy(inputs))
    changed[3]["providers"]["grok-cli"]["canary_passed"] = False
    with pytest.raises(ProviderRecordError, match="grok|canary|qualification"):
        assert_paid_run_ready(*changed)

    changed = list(copy.deepcopy(inputs))
    changed[3]["providers"]["codex"]["record_replay_passed"] = False
    with pytest.raises(ProviderRecordError, match="codex|record|replay|qualification"):
        assert_paid_run_ready(*changed)
