"""Frozen provider-specific construction and offline canary preflight."""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import tempfile
import tomllib
import uuid
from dataclasses import asdict, replace
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Mapping

from .canary import CanaryError, CanarySpec


CANARY_SPEC_VERSION = "provider-canary-spec-v1"
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_KNOWN_CREDENTIAL_NAMES = {
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "AWS_ACCESS_KEY_ID",
    "AWS_BEARER_TOKEN_BEDROCK",
    "AWS_PROFILE",
    "AWS_SECRET_ACCESS_KEY",
    "AWS_SESSION_TOKEN",
    "CODEX_API_KEY",
    "CODEX_ACCESS_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "GROK_API_KEY",
    "OPENAI_API_KEY",
    "XAI_API_KEY",
}
_APPROVED_CREDENTIAL_ROUTES = {
    ("claude", "anthropic-api-key"): {"ANTHROPIC_API_KEY"},
    ("claude", "aws-profile"): {"AWS_PROFILE"},
    ("codex", "openai-api-key"): {"OPENAI_API_KEY"},
    ("grok-cli", "bedrock-token-file"): set(),
    ("grok-cli", "xai-api-key"): {"XAI_API_KEY"},
}


def _sha256_path(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _contract_digest(spec: CanarySpec) -> str:
    value = asdict(spec)
    value.pop("contract_sha256", None)
    return hashlib.sha256(
        json.dumps(value, default=str, separators=(",", ":"), sort_keys=True).encode(
            "utf-8"
        )
    ).hexdigest()


def _seal(spec: CanarySpec) -> CanarySpec:
    return replace(spec, contract_sha256=_contract_digest(spec))


def _identity(
    *,
    provider: str,
    executable: Path,
    executable_sha256: str,
    expected_cli_version: str,
    requested_model: str,
    billing_route: str,
    credential_route: str,
    credential_environment_names: tuple[str, ...],
) -> dict[str, Any]:
    if not executable.is_absolute():
        raise CanaryError(f"{provider} canary executable path must be absolute")
    resolved = executable.resolve()
    if not resolved.is_file():
        raise CanaryError(f"{provider} canary executable is missing: {resolved}")
    if not _SHA256.fullmatch(executable_sha256):
        raise CanaryError(f"{provider} executable sha256 is invalid")
    if _sha256_path(resolved) != executable_sha256:
        raise CanaryError(f"{provider} executable integrity mismatch")
    for name, value in (
        ("expected_cli_version", expected_cli_version),
        ("requested_model", requested_model),
        ("billing_route", billing_route),
        ("credential_route", credential_route),
    ):
        if not value:
            raise CanaryError(f"{provider} {name} is required")
    if len(set(credential_environment_names)) != len(credential_environment_names):
        raise CanaryError(f"{provider} credential environment names must be unique")
    unknown = set(credential_environment_names) - _KNOWN_CREDENTIAL_NAMES
    if unknown:
        raise CanaryError(
            f"{provider} credential names are not approved: {sorted(unknown)}"
        )
    expected_names = _APPROVED_CREDENTIAL_ROUTES.get((provider, credential_route))
    if expected_names is None:
        raise CanaryError(f"{provider} credential route is not approved")
    if set(credential_environment_names) != expected_names:
        raise CanaryError(f"{provider} credential route binding is invalid")
    return {
        "provider": provider,
        "requested_model": requested_model,
        "executable": resolved,
        "executable_sha256": executable_sha256,
        "cli_version": expected_cli_version,
        "expected_cli_version": expected_cli_version,
        "parser_provider": provider,
        "billing_route": billing_route,
        "spec_version": CANARY_SPEC_VERSION,
        "credential_route": credential_route,
        "credential_environment_names": credential_environment_names,
    }


def build_claude_canary_spec(
    *,
    executable: Path,
    executable_sha256: str,
    expected_cli_version: str,
    requested_model: str,
    billing_route: str,
    credential_route: str,
    credential_environment_names: tuple[str, ...],
    session_id: str,
    max_budget_usd: str,
    max_output_tokens: int,
    bedrock_region: str | None = None,
) -> CanarySpec:
    """Construct the only supported Claude CLI record-only canary shape."""
    identity = _identity(
        provider="claude",
        executable=executable,
        executable_sha256=executable_sha256,
        expected_cli_version=expected_cli_version,
        requested_model=requested_model,
        billing_route=billing_route,
        credential_route=credential_route,
        credential_environment_names=credential_environment_names,
    )
    try:
        budget = Decimal(max_budget_usd)
        uuid.UUID(session_id)
    except (InvalidOperation, ValueError) as exc:
        raise CanaryError("Claude canary caps and session id are invalid") from exc
    if not budget.is_finite() or budget <= 0 or max_output_tokens < 1:
        raise CanaryError("Claude canary caps and session id are required")
    safe_environment = [("CLAUDE_CODE_MAX_OUTPUT_TOKENS", str(max_output_tokens))]
    if credential_route == "aws-profile":
        if not bedrock_region:
            raise CanaryError("Claude Bedrock canary region is required")
        safe_environment.extend(
            (
                ("CLAUDE_CODE_USE_BEDROCK", "1"),
                ("AWS_REGION", bedrock_region),
                ("ANTHROPIC_BEDROCK_REGION", bedrock_region),
            )
        )
    return _seal(
        CanarySpec(
            **identity,
            argv=(
                "--print",
                "--output-format",
                "json",
                "--input-format",
                "text",
                "--model",
                requested_model,
                "--effort",
                "low",
                "--max-budget-usd",
                max_budget_usd,
                "--no-session-persistence",
                "--session-id",
                session_id,
                "--bare",
                "--restricted",
                "--tools",
                "",
                "--strict-mcp-config",
                "--mcp-config",
                '{"mcpServers":{}}',
                "--disable-slash-commands",
                "--no-chrome",
                "--permission-mode",
                "plan",
                "--permission-prompts",
                "none",
                "--prompt-suggestions",
                "false",
                "--system-prompt",
                "Return exactly the nonce and no other text.",
                "{nonce}",
            ),
            safe_environment=tuple(safe_environment),
            hard_caps=(
                ("max_budget_usd", max_budget_usd),
                ("max_output_tokens", max_output_tokens),
            ),
            paid_canary_eligible=False,
            ineligibility_reasons=(
                "cli_turn_or_retry_cap_unavailable",
                "exact_billing_route_pricing_not_frozen",
            ),
        )
    )


def build_codex_canary_spec(
    *,
    executable: Path,
    executable_sha256: str,
    expected_cli_version: str,
    requested_model: str,
    billing_route: str,
    credential_route: str,
    credential_environment_names: tuple[str, ...],
) -> CanarySpec:
    """Construct the pinned Codex CLI shape, which remains paid-ineligible."""
    identity = _identity(
        provider="codex",
        executable=executable,
        executable_sha256=executable_sha256,
        expected_cli_version=expected_cli_version,
        requested_model=requested_model,
        billing_route=billing_route,
        credential_route=credential_route,
        credential_environment_names=credential_environment_names,
    )
    return _seal(
        CanarySpec(
            **identity,
            argv=(
                "-c",
                'approval_policy="never"',
                "-c",
                'model_reasoning_effort="low"',
                "exec",
                "--ephemeral",
                "--skip-git-repo-check",
                "--ignore-user-config",
                "--ignore-rules",
                "--strict-config",
                "--model",
                requested_model,
                "--sandbox",
                "read-only",
                "--json",
                "{nonce}",
            ),
            paid_canary_eligible=False,
            ineligibility_reasons=(
                "hard_output_or_spend_cap_unavailable",
                "resolved_model_identity_unavailable",
            ),
        )
    )


def build_grok_canary_spec(
    *,
    executable: Path,
    executable_sha256: str,
    expected_cli_version: str,
    requested_model: str,
    billing_route: str,
    credential_route: str,
    credential_environment_names: tuple[str, ...],
    session_id: str,
    max_turns: int,
    max_completion_tokens: int,
    max_retries: int,
    configuration_path: Path,
    configuration_sha256: str,
) -> CanarySpec:
    """Construct the Grok CLI shape bound to an immutable isolated config."""
    identity = _identity(
        provider="grok-cli",
        executable=executable,
        executable_sha256=executable_sha256,
        expected_cli_version=expected_cli_version,
        requested_model=requested_model,
        billing_route=billing_route,
        credential_route=credential_route,
        credential_environment_names=credential_environment_names,
    )
    if not configuration_path.is_absolute():
        raise CanaryError("Grok canary configuration path must be absolute")
    config = configuration_path.resolve()
    if config.name != "config.toml":
        raise CanaryError("Grok canary configuration must be GROK_HOME/config.toml")
    try:
        configuration = tomllib.loads(config.read_text(encoding="utf-8"))
        uuid.UUID(session_id)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, ValueError) as exc:
        raise CanaryError("Grok canary configuration is invalid") from exc
    models = configuration.get("models")
    if not isinstance(models, dict):
        raise CanaryError("Grok canary configuration lacks models")
    configured_caps = (
        models.get("max_completion_tokens"),
        models.get("max_retries"),
    )
    if configured_caps != (max_completion_tokens, max_retries):
        raise CanaryError("Grok canary configuration caps do not match")
    if models.get("default") != requested_model or models.get("allowed_models") != [
        requested_model
    ]:
        raise CanaryError("Grok canary configuration model binding does not match")
    model_catalog = configuration.get("model")
    model_config = (
        model_catalog.get(requested_model)
        if isinstance(model_catalog, dict)
        else None
    )
    if (
        not isinstance(model_config, dict)
        or model_config.get("model") != requested_model
    ):
        raise CanaryError("Grok canary named model binding does not match")
    if (
        credential_route == "xai-api-key"
        and model_config.get("env_key") != "XAI_API_KEY"
    ):
        raise CanaryError("Grok canary credential binding does not match")
    if (
        not config.is_file()
        or not _SHA256.fullmatch(configuration_sha256)
        or _sha256_path(config) != configuration_sha256
    ):
        raise CanaryError("Grok canary configuration integrity mismatch")
    if not session_id or max_turns < 1 or max_completion_tokens < 1 or max_retries < 0:
        raise CanaryError("Grok canary caps and session id are invalid")
    return _seal(
        CanarySpec(
            **identity,
            argv=(
                "--single",
                "{nonce}",
                "--model",
                requested_model,
                "--output-format",
                "json",
                "--max-turns",
                str(max_turns),
                "--session-id",
                session_id,
                "--reasoning-effort",
                "low",
                "--verbatim",
                "--system-prompt-override",
                "Return exactly the nonce and no other text.",
                "--tools",
                "",
                "--no-subagents",
                "--disable-web-search",
                "--no-plan",
                "--no-auto-update",
                "--permission-mode",
                "dontAsk",
            ),
            safe_environment=(
                ("GROK_HOME", str(config.parent)),
                ("GROK_DISABLE_AUTOUPDATER", "1"),
            ),
            hard_caps=(
                ("max_turns", max_turns),
                ("max_completion_tokens", max_completion_tokens),
                ("max_retries", max_retries),
            ),
            configuration_path=config,
            configuration_sha256=configuration_sha256,
            paid_canary_eligible=False,
            ineligibility_reasons=("hard_dollar_or_account_cap_unavailable",),
        )
    )


def validate_canary_preflight(
    spec: CanarySpec,
    *,
    observed_cli_version: str | None,
    credential_environment: Mapping[str, str],
) -> dict[str, Any]:
    """Validate frozen identity and auth-route evidence without model execution."""
    reasons: list[str] = []
    if spec.spec_version != CANARY_SPEC_VERSION:
        reasons.append("spec_version_mismatch")
    if spec.contract_sha256 is None or _contract_digest(spec) != spec.contract_sha256:
        reasons.append("spec_contract_mismatch")
    if not all(
        (
            spec.requested_model,
            spec.billing_route,
            spec.credential_route,
            spec.expected_cli_version,
        )
    ):
        reasons.append("identity_binding_missing")
    executable = spec.executable.resolve()
    executable_valid = (
        executable.is_file() and _sha256_path(executable) == spec.executable_sha256
    )
    runtime_cli_version: str | None = None
    version_stdout_sha256: str | None = None
    version_stderr_sha256: str | None = None
    version_argv = [str(executable)]
    if spec.provider == "grok-cli":
        version_argv.append("--no-auto-update")
    version_argv.append("--version")
    if not executable_valid:
        reasons.append("executable_integrity_mismatch")
    else:
        try:
            temporary_root = Path.home() / "tmp"
            temporary_root.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(
                prefix="provider-canary-version-", dir=temporary_root
            ) as temporary_directory:
                isolated = Path(temporary_directory)
                version_result = subprocess.run(
                    version_argv,
                    cwd=isolated,
                    env={
                        "HOME": str(isolated),
                        "PATH": "/usr/bin:/bin",
                        "GROK_DISABLE_AUTOUPDATER": "1",
                    },
                    capture_output=True,
                    check=True,
                    timeout=5,
                )
            version_stdout_sha256 = hashlib.sha256(version_result.stdout).hexdigest()
            version_stderr_sha256 = hashlib.sha256(version_result.stderr).hexdigest()
            version_lines = (
                version_result.stdout.decode("utf-8").strip()
                or version_result.stderr.decode("utf-8").strip()
            ).splitlines()
            runtime_cli_version = version_lines[0]
        except (OSError, subprocess.SubprocessError, UnicodeDecodeError, IndexError):
            reasons.append("cli_version_observation_failed")
    if runtime_cli_version != spec.expected_cli_version:
        reasons.append("cli_version_mismatch")
    if observed_cli_version is not None and observed_cli_version != runtime_cli_version:
        reasons.append("observed_version_evidence_mismatch")
    declared = set(spec.credential_environment_names)
    active = {
        name
        for name in _KNOWN_CREDENTIAL_NAMES
        if credential_environment.get(name)
    }
    if not declared:
        reasons.append("credential_route_unbound")
    elif active != declared:
        reasons.append("credential_route_mismatch")
    if spec.configuration_path is not None:
        config = spec.configuration_path.resolve()
        if (
            not config.is_file()
            or spec.configuration_sha256 is None
            or _sha256_path(config) != spec.configuration_sha256
        ):
            reasons.append("configuration_integrity_mismatch")
    serialized = json.dumps(
        {
            "credential_route": spec.credential_route,
            "credential_environment_names": spec.credential_environment_names,
            "safe_environment": spec.safe_environment,
        },
        sort_keys=True,
    )
    leaked_values = [
        value
        for name, value in credential_environment.items()
        if name in active and value and value in serialized
    ]
    if leaked_values:
        reasons.append("credential_value_leaked")
    reasons.extend(spec.ineligibility_reasons)
    return {
        "spec_version": spec.spec_version,
        "contract_sha256": spec.contract_sha256,
        "provider": spec.provider,
        "requested_model": spec.requested_model,
        "billing_route": spec.billing_route,
        "credential_route": spec.credential_route,
        "credential_environment_names": list(spec.credential_environment_names),
        "expected_cli_version": spec.expected_cli_version,
        "observed_cli_version": runtime_cli_version,
        "version_argv": version_argv,
        "version_stdout_sha256": version_stdout_sha256,
        "version_stderr_sha256": version_stderr_sha256,
        "identity_verified": not any(
            reason
            in {
                "spec_version_mismatch",
                "cli_version_mismatch",
                "executable_integrity_mismatch",
                "credential_route_unbound",
                "credential_route_mismatch",
                "configuration_integrity_mismatch",
                "credential_value_leaked",
                "spec_contract_mismatch",
                "identity_binding_missing",
                "cli_version_observation_failed",
                "observed_version_evidence_mismatch",
            }
            for reason in reasons
        ),
        "paid_canary_eligible": bool(spec.paid_canary_eligible and not reasons),
        "reasons": list(dict.fromkeys(reasons)),
    }
