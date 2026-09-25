"""Offline contracts for provider-specific record-only canary specifications."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any, Callable

import pytest

from claude_ctx_py.experiment.canary import (
    CanaryError,
    CanarySpec,
    run_record_only_canary,
)
from claude_ctx_py.experiment.canary_specs import (
    build_claude_canary_spec,
    build_codex_canary_spec,
    build_grok_canary_spec,
    validate_canary_preflight,
)
from claude_ctx_py.experiment.manifests import load_and_verify_manifest


REPO_ROOT = Path(__file__).resolve().parents[2]
CANARY_SPECS_MANIFEST = (
    REPO_ROOT / "data/model-workflow-experiment/canary-specs-v1.json"
)
SPEC_VERSION = "provider-canary-spec-v1"
SESSION_ID = "12345678-1234-4234-8234-123456789abc"


def _executable(
    tmp_path: Path, name: str, *, version: str = "fixture-cli 1.0"
) -> tuple[Path, str]:
    executable = tmp_path / name
    executable.write_text(
        "#!/bin/sh\n"
        'for argument in "$@"; do\n'
        '  if [ "$argument" = "--version" ]; then\n'
        f"    printf '%s\\n' '{version}'\n"
        "    exit 0\n"
        "  fi\n"
        "done\n"
        "exit 91\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    return executable.resolve(), hashlib.sha256(executable.read_bytes()).hexdigest()


def _common(
    executable: Path,
    executable_sha256: str,
    *,
    version: str,
    model: str,
    billing_route: str,
    credential_route: str,
    credential_name: str,
) -> dict[str, Any]:
    return {
        "executable": executable,
        "executable_sha256": executable_sha256,
        "expected_cli_version": version,
        "requested_model": model,
        "billing_route": billing_route,
        "credential_route": credential_route,
        "credential_environment_names": (credential_name,),
    }


def _repository(tmp_path: Path) -> Path:
    repository = tmp_path / "repository"
    repository.mkdir()
    (repository / "tracked.txt").write_text("baseline\n", encoding="utf-8")
    subprocess.run(
        ["git", "init", "--quiet"], cwd=repository, check=True, capture_output=True
    )
    subprocess.run(
        ["git", "add", "tracked.txt"], cwd=repository, check=True, capture_output=True
    )
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=Canary Fixture",
            "-c",
            "user.email=canary@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "fixture baseline",
        ],
        cwd=repository,
        check=True,
        capture_output=True,
    )
    return repository


def _claude_spec(tmp_path: Path) -> CanarySpec:
    executable, digest = _executable(
        tmp_path, "claude-fixture", version="2.1.282 (Claude Code)"
    )
    return build_claude_canary_spec(
        **_common(
            executable,
            digest,
            version="2.1.282 (Claude Code)",
            model="claude-sonnet-5-20260901",
            billing_route="anthropic-api-standard",
            credential_route="anthropic-api-key",
            credential_name="ANTHROPIC_API_KEY",
        ),
        session_id=SESSION_ID,
        max_budget_usd="0.05",
        max_output_tokens=128,
    )


def _codex_spec(tmp_path: Path) -> CanarySpec:
    executable, digest = _executable(
        tmp_path, "codex-fixture", version="codex-cli 0.148.0"
    )
    return build_codex_canary_spec(
        **_common(
            executable,
            digest,
            version="codex-cli 0.148.0",
            model="gpt-5.6-sol",
            billing_route="openai-api-standard",
            credential_route="openai-api-key",
            credential_name="OPENAI_API_KEY",
        )
    )


def _grok_config(tmp_path: Path) -> tuple[Path, str]:
    grok_home = tmp_path / "grok-home"
    grok_home.mkdir(exist_ok=True)
    path = grok_home / "config.toml"
    path.write_text(
        "[models]\n"
        'default = "xai.grok-4.6"\n'
        'allowed_models = ["xai.grok-4.6"]\n'
        "max_completion_tokens = 128\n"
        "max_retries = 0\n"
        "\n"
        '[model."xai.grok-4.6"]\n'
        'model = "xai.grok-4.6"\n'
        'env_key = "XAI_API_KEY"\n',
        encoding="utf-8",
    )
    return path.resolve(), hashlib.sha256(path.read_bytes()).hexdigest()


def _grok_spec(tmp_path: Path) -> CanarySpec:
    executable, digest = _executable(
        tmp_path, "grok-fixture", version="grok 1.0.39 (fixture) [stable]"
    )
    config_path, config_digest = _grok_config(tmp_path)
    return build_grok_canary_spec(
        **_common(
            executable,
            digest,
            version="grok 1.0.39 (fixture) [stable]",
            model="xai.grok-4.6",
            billing_route="xai-api-standard",
            credential_route="xai-api-key",
            credential_name="XAI_API_KEY",
        ),
        session_id=SESSION_ID,
        max_turns=1,
        max_completion_tokens=128,
        max_retries=0,
        configuration_path=config_path,
        configuration_sha256=config_digest,
    )


@pytest.mark.unit
def test_frozen_canary_specs_manifest_remains_preflight_only() -> None:
    manifest = load_and_verify_manifest(CANARY_SPECS_MANIFEST)

    assert manifest["manifest_type"] == "model_workflow_canary_specs"
    assert manifest["version"] == SPEC_VERSION
    assert manifest["status"] == "frozen"
    assert manifest["paid_run_ready"] is False
    assert set(manifest["providers"]) == {"claude", "codex", "grok-cli"}
    builder_path = (CANARY_SPECS_MANIFEST.parent / manifest["builder_path"]).resolve()
    assert manifest["builder_sha256"] == hashlib.sha256(
        builder_path.read_bytes()
    ).hexdigest()


@pytest.mark.unit
def test_claude_builder_pins_supported_safety_flags_and_marks_gaps_ineligible(
    tmp_path: Path,
) -> None:
    spec = _claude_spec(tmp_path)

    assert spec.spec_version == SPEC_VERSION
    assert spec.provider == "claude"
    assert spec.parser_provider == "claude"
    assert spec.executable.is_absolute()
    assert spec.expected_cli_version == "2.1.282 (Claude Code)"
    assert spec.requested_model == "claude-sonnet-5-20260901"
    assert spec.billing_route == "anthropic-api-standard"
    assert spec.credential_route == "anthropic-api-key"
    assert spec.credential_environment_names == ("ANTHROPIC_API_KEY",)
    assert tuple(spec.argv) == (
        "--print",
        "--output-format",
        "json",
        "--input-format",
        "text",
        "--model",
        "claude-sonnet-5-20260901",
        "--effort",
        "low",
        "--max-budget-usd",
        "0.05",
        "--no-session-persistence",
        "--session-id",
        SESSION_ID,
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
    )
    assert dict(spec.safe_environment) == {
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": "128",
    }
    assert dict(spec.hard_caps) == {
        "max_budget_usd": "0.05",
        "max_output_tokens": 128,
    }
    assert spec.paid_canary_eligible is False
    assert "cli_turn_or_retry_cap_unavailable" in spec.ineligibility_reasons
    assert "exact_billing_route_pricing_not_frozen" in spec.ineligibility_reasons
    for forbidden in (
        "--fallback-model",
        "--continue",
        "--resume",
        "--dangerously-skip-permissions",
    ):
        assert forbidden not in spec.argv


@pytest.mark.unit
def test_codex_builder_is_explicitly_ineligible_without_output_or_spend_caps(
    tmp_path: Path,
) -> None:
    spec = _codex_spec(tmp_path)

    assert spec.spec_version == SPEC_VERSION
    assert spec.provider == "codex"
    assert spec.requested_model == "gpt-5.6-sol"
    assert spec.billing_route == "openai-api-standard"
    assert tuple(spec.argv) == (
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
        "gpt-5.6-sol",
        "--sandbox",
        "read-only",
        "--json",
        "{nonce}",
    )
    assert dict(spec.hard_caps) == {}
    assert spec.paid_canary_eligible is False
    assert "hard_output_or_spend_cap_unavailable" in spec.ineligibility_reasons
    for forbidden in (
        "--oss",
        "--local-provider",
        "--dangerously-bypass-approvals-and-sandbox",
        "--dangerously-bypass-hook-trust",
        "--add-dir",
    ):
        assert forbidden not in spec.argv


@pytest.mark.unit
def test_grok_builder_binds_frozen_completion_and_retry_caps_but_not_dollars(
    tmp_path: Path,
) -> None:
    spec = _grok_spec(tmp_path)
    config_path = Path(str(spec.configuration_path))

    assert spec.spec_version == SPEC_VERSION
    assert spec.provider == "grok-cli"
    assert spec.requested_model == "xai.grok-4.6"
    assert spec.billing_route == "xai-api-standard"
    assert tuple(spec.argv) == (
        "--single",
        "{nonce}",
        "--model",
        "xai.grok-4.6",
        "--output-format",
        "json",
        "--max-turns",
        "1",
        "--session-id",
        SESSION_ID,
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
    )
    assert config_path.is_absolute()
    assert spec.configuration_sha256 == hashlib.sha256(
        config_path.read_bytes()
    ).hexdigest()
    assert dict(spec.safe_environment) == {
        "GROK_HOME": str(config_path.parent),
        "GROK_DISABLE_AUTOUPDATER": "1",
    }
    assert dict(spec.hard_caps) == {
        "max_turns": 1,
        "max_completion_tokens": 128,
        "max_retries": 0,
    }
    assert spec.paid_canary_eligible is False
    assert "hard_dollar_or_account_cap_unavailable" in spec.ineligibility_reasons
    for forbidden in (
        "--always-approve",
        "--continue",
        "--resume",
        "--worktree",
        "--allow-mcp-tools",
    ):
        assert forbidden not in spec.argv


@pytest.mark.unit
@pytest.mark.parametrize(
    "builder",
    [
        build_claude_canary_spec,
        build_codex_canary_spec,
        build_grok_canary_spec,
    ],
)
def test_builders_do_not_accept_caller_argv_overrides(
    tmp_path: Path, builder: Callable[..., CanarySpec]
) -> None:
    executable, digest = _executable(tmp_path, f"{builder.__name__}-fixture")
    route = {
        build_claude_canary_spec: ("anthropic-api-key", "ANTHROPIC_API_KEY"),
        build_codex_canary_spec: ("openai-api-key", "OPENAI_API_KEY"),
        build_grok_canary_spec: ("xai-api-key", "XAI_API_KEY"),
    }[builder]
    common = _common(
        executable,
        digest,
        version="fixture-cli 1.0",
        model="xai.grok-4.6" if builder is build_grok_canary_spec else "fixture-model",
        billing_route="fixture-route",
        credential_route=route[0],
        credential_name=route[1],
    )
    provider_specific: dict[str, Any] = {}
    if builder is build_claude_canary_spec:
        provider_specific = {
            "session_id": SESSION_ID,
            "max_budget_usd": "0.05",
            "max_output_tokens": 128,
        }
    elif builder is build_grok_canary_spec:
        config_path, config_digest = _grok_config(tmp_path)
        provider_specific = {
            "session_id": SESSION_ID,
            "max_turns": 1,
            "max_completion_tokens": 128,
            "max_retries": 0,
            "configuration_path": config_path,
            "configuration_sha256": config_digest,
        }

    with pytest.raises(TypeError):
        builder(
            **common,
            **provider_specific,
            argv=("--dangerously-bypass-safety", "{nonce}"),
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("builder", "credential_name", "secret"),
    [
        (_claude_spec, "ANTHROPIC_API_KEY", "anthropic-secret-value"),
        (_codex_spec, "OPENAI_API_KEY", "openai-secret-value"),
        (_grok_spec, "XAI_API_KEY", "xai-secret-value"),
    ],
)
def test_preflight_matches_runtime_version_and_records_only_credential_names(
    tmp_path: Path,
    builder: Callable[[Path], CanarySpec],
    credential_name: str,
    secret: str,
) -> None:
    spec = builder(tmp_path)

    result = validate_canary_preflight(
        spec,
        observed_cli_version=spec.expected_cli_version,
        credential_environment={credential_name: secret},
    )

    assert result["identity_verified"] is True
    assert result["expected_cli_version"] == spec.expected_cli_version
    assert result["observed_cli_version"] == spec.expected_cli_version
    assert result["credential_route"] == spec.credential_route
    assert result["credential_environment_names"] == [credential_name]
    serialized_spec = json.dumps(dataclasses.asdict(spec), default=str, sort_keys=True)
    serialized_result = json.dumps(result, default=str, sort_keys=True)
    assert secret not in serialized_spec
    assert secret not in serialized_result


@pytest.mark.unit
def test_paid_ineligible_provider_attempt_leaks_no_secret_or_event(
    tmp_path: Path,
) -> None:
    secret = "unique-canary-secret-sentinel"
    state_dir = tmp_path / "state"

    with pytest.raises(CanaryError, match="preflight|eligible") as caught:
        run_record_only_canary(
            _claude_spec(tmp_path),
            state_dir=state_dir,
            repository=_repository(tmp_path),
            run_id="ineligible-claude",
            nonce="offline-canary-nonce",
            timeout_seconds=1,
            max_output_bytes=4096,
            environment={"ANTHROPIC_API_KEY": secret},
        )

    assert secret not in str(caught.value)
    assert not (state_dir / "canary-events.jsonl").exists()
    assert not (state_dir / "canaries" / "ineligible-claude").exists()


@pytest.mark.unit
@pytest.mark.parametrize(
    "override_name",
    [
        "HOME",
        "PATH",
        "XDG_STATE_HOME",
        "MODEL_WORKFLOW_CANARY_STATE_DIR",
        "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "AWS_REGION",
    ],
)
def test_provider_launch_rejects_caller_environment_overrides_before_state(
    tmp_path: Path, override_name: str
) -> None:
    state_dir = tmp_path / "state"

    with pytest.raises(CanaryError, match="credential environment|exact"):
        run_record_only_canary(
            _claude_spec(tmp_path),
            state_dir=state_dir,
            repository=_repository(tmp_path),
            run_id=f"override-{override_name.lower().replace('_', '-')}",
            nonce="offline-canary-nonce",
            timeout_seconds=1,
            max_output_bytes=4096,
            environment={
                "ANTHROPIC_API_KEY": "secret",
                override_name: "caller-controlled",
            },
        )

    assert not (state_dir / "canary-events.jsonl").exists()


@pytest.mark.unit
def test_preflight_rejects_missing_multiple_or_mismatched_credential_routes(
    tmp_path: Path,
) -> None:
    spec = _claude_spec(tmp_path)

    for environment in (
        {},
        {"ANTHROPIC_API_KEY": ""},
        {
            "ANTHROPIC_API_KEY": "anthropic-secret",
            "AWS_PROFILE": "unexpected-second-route",
        },
    ):
        result = validate_canary_preflight(
            spec,
            observed_cli_version=spec.expected_cli_version,
            credential_environment=environment,
        )
        assert result["identity_verified"] is False
        assert "credential_route_mismatch" in result["reasons"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("builder", "credential_route", "credential_name"),
    [
        (_claude_spec, "openai-api-key", "OPENAI_API_KEY"),
        (_codex_spec, "xai-api-key", "XAI_API_KEY"),
        (_grok_spec, "anthropic-api-key", "ANTHROPIC_API_KEY"),
    ],
)
def test_builders_reject_credentials_from_another_provider_route(
    tmp_path: Path,
    builder: Callable[[Path], CanarySpec],
    credential_route: str,
    credential_name: str,
) -> None:
    spec = builder(tmp_path)
    common = {
        "executable": spec.executable,
        "executable_sha256": spec.executable_sha256,
        "expected_cli_version": spec.expected_cli_version,
        "requested_model": spec.requested_model,
        "billing_route": spec.billing_route,
        "credential_route": credential_route,
        "credential_environment_names": (credential_name,),
    }

    with pytest.raises(CanaryError, match="credential route|approved|binding"):
        if builder is _claude_spec:
            build_claude_canary_spec(
                **common,
                session_id=SESSION_ID,
                max_budget_usd="0.05",
                max_output_tokens=128,
            )
        elif builder is _codex_spec:
            build_codex_canary_spec(**common)
        else:
            config_path, config_digest = _grok_config(tmp_path)
            build_grok_canary_spec(
                **common,
                session_id=SESSION_ID,
                max_turns=1,
                max_completion_tokens=128,
                max_retries=0,
                configuration_path=config_path,
                configuration_sha256=config_digest,
            )


@pytest.mark.unit
def test_preflight_rejects_runtime_version_drift(tmp_path: Path) -> None:
    executable, digest = _executable(
        tmp_path, "codex-drifted", version="codex-cli 0.149.0"
    )
    spec = build_codex_canary_spec(
        **_common(
            executable,
            digest,
            version="codex-cli 0.148.0",
            model="gpt-5.6-sol",
            billing_route="openai-api-standard",
            credential_route="openai-api-key",
            credential_name="OPENAI_API_KEY",
        )
    )

    result = validate_canary_preflight(
        spec,
        observed_cli_version="codex-cli 0.149.0",
        credential_environment={"OPENAI_API_KEY": "secret"},
    )

    assert result["identity_verified"] is False
    assert "cli_version_mismatch" in result["reasons"]


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("requested_model", "", "model"),
        ("billing_route", "", "billing|route"),
        ("credential_route", "", "credential|route"),
        ("expected_cli_version", "", "version"),
        ("executable_sha256", "0" * 64, "executable|integrity|digest"),
    ],
)
def test_preflight_rejects_unbound_identity_or_executable_drift(
    tmp_path: Path, field: str, value: object, match: str
) -> None:
    spec = dataclasses.replace(_claude_spec(tmp_path), **{field: value})

    result = validate_canary_preflight(
        spec,
        observed_cli_version=spec.expected_cli_version or "missing",
        credential_environment={"ANTHROPIC_API_KEY": "secret"},
    )

    assert result["identity_verified"] is False, match


@pytest.mark.unit
@pytest.mark.parametrize(
    "mutation",
    [
        lambda spec: dataclasses.replace(
            spec,
            argv=tuple(
                part for part in spec.argv if part != "--no-session-persistence"
            ),
        ),
        lambda spec: dataclasses.replace(
            spec, argv=(*spec.argv, "--max-budget-usd", "50.00")
        ),
        lambda spec: dataclasses.replace(
            spec, safe_environment={"CLAUDE_CODE_MAX_OUTPUT_TOKENS": "999999"}
        ),
        lambda spec: dataclasses.replace(
            spec, hard_caps={"max_budget_usd": "50.00", "max_output_tokens": 999999}
        ),
    ],
)
def test_claude_preflight_rejects_removed_or_overridden_safety_caps(
    tmp_path: Path, mutation: Callable[[CanarySpec], CanarySpec]
) -> None:
    spec = mutation(_claude_spec(tmp_path))

    result = validate_canary_preflight(
        spec,
        observed_cli_version=spec.expected_cli_version,
        credential_environment={"ANTHROPIC_API_KEY": "secret"},
    )

    assert result["identity_verified"] is False
    assert any(
        "safety" in reason or "cap" in reason or "spec" in reason
        for reason in result["reasons"]
    )


@pytest.mark.unit
@pytest.mark.parametrize(
    ("builder", "credential_name", "mutation"),
    [
        (
            _codex_spec,
            "OPENAI_API_KEY",
            lambda spec: dataclasses.replace(
                spec, argv=(*spec.argv, "--dangerously-bypass-hook-trust")
            ),
        ),
        (
            _grok_spec,
            "XAI_API_KEY",
            lambda spec: dataclasses.replace(
                spec, hard_caps=(("max_turns", 99),)
            ),
        ),
        (
            _grok_spec,
            "XAI_API_KEY",
            lambda spec: dataclasses.replace(spec, safe_environment=()),
        ),
    ],
)
def test_preflight_rejects_any_provider_safety_contract_mutation(
    tmp_path: Path,
    builder: Callable[[Path], CanarySpec],
    credential_name: str,
    mutation: Callable[[CanarySpec], CanarySpec],
) -> None:
    spec = mutation(builder(tmp_path))

    result = validate_canary_preflight(
        spec,
        observed_cli_version=spec.expected_cli_version,
        credential_environment={credential_name: "secret"},
    )

    assert result["identity_verified"] is False
    assert "spec_contract_mismatch" in result["reasons"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "builder",
    [_claude_spec, _codex_spec, _grok_spec],
)
def test_specs_are_deeply_immutable(
    tmp_path: Path, builder: Callable[[Path], CanarySpec]
) -> None:
    spec = builder(tmp_path)

    with pytest.raises(dataclasses.FrozenInstanceError):
        spec.requested_model = "different-model"  # type: ignore[misc]
    with pytest.raises(TypeError):
        spec.hard_caps["injected"] = 1  # type: ignore[index]


@pytest.mark.unit
def test_grok_preflight_rejects_changed_or_weakened_frozen_configuration(
    tmp_path: Path,
) -> None:
    spec = _grok_spec(tmp_path)
    config_path = Path(str(spec.configuration_path))
    config_path.write_text(
        "[models]\n"
        'default = "xai.grok-4.6"\n'
        'allowed_models = ["xai.grok-4.6"]\n'
        "max_completion_tokens = 4096\n"
        "max_retries = 9\n"
        "\n"
        '[model."xai.grok-4.6"]\n'
        'model = "xai.grok-4.6"\n'
        'env_key = "XAI_API_KEY"\n',
        encoding="utf-8",
    )

    result = validate_canary_preflight(
        spec,
        observed_cli_version=spec.expected_cli_version,
        credential_environment={"XAI_API_KEY": "secret"},
    )

    assert result["identity_verified"] is False
    assert "configuration_integrity_mismatch" in result["reasons"]


@pytest.mark.unit
@pytest.mark.parametrize(
    "configuration",
    [
        (
            "[models]\n"
            'default = "xai.grok-4.6"\n'
            'allowed_models = ["xai.grok-4.6"]\n'
            "max_completion_tokens = 4096\n"
            "max_retries = 0\n"
            "\n"
            '[model."xai.grok-4.6"]\n'
            'model = "xai.grok-4.6"\n'
            'env_key = "XAI_API_KEY"\n'
        ),
        (
            "[models]\n"
            'default = "different-model"\n'
            'allowed_models = ["different-model"]\n'
            "max_completion_tokens = 128\n"
            "max_retries = 0\n"
            "\n"
            '[model."different-model"]\n'
            'model = "different-model"\n'
            'env_key = "XAI_API_KEY"\n'
        ),
    ],
)
def test_grok_builder_rejects_freshly_hashed_config_that_weakens_contract(
    tmp_path: Path, configuration: str
) -> None:
    executable, digest = _executable(tmp_path, "grok-fixture")
    grok_home = tmp_path / "grok-home"
    grok_home.mkdir()
    config_path = grok_home / "config.toml"
    config_path.write_text(configuration, encoding="utf-8")

    with pytest.raises(CanaryError, match="configuration|caps|model"):
        build_grok_canary_spec(
            **_common(
                executable,
                digest,
                version="fixture-cli 1.0",
                model="xai.grok-4.6",
                billing_route="xai-api-standard",
                credential_route="xai-api-key",
                credential_name="XAI_API_KEY",
            ),
            session_id=SESSION_ID,
            max_turns=1,
            max_completion_tokens=128,
            max_retries=0,
            configuration_path=config_path.resolve(),
            configuration_sha256=hashlib.sha256(config_path.read_bytes()).hexdigest(),
        )


@pytest.mark.unit
@pytest.mark.parametrize(
    "relative_field",
    ["executable", "configuration_path"],
)
def test_builders_reject_relative_executable_and_configuration_paths(
    tmp_path: Path, relative_field: str
) -> None:
    executable, digest = _executable(tmp_path, "grok-fixture")
    config_path, config_digest = _grok_config(tmp_path)
    arguments = _common(
        executable,
        digest,
        version="grok fixture 1.0",
        model="xai.grok-4.6",
        billing_route="xai-api-standard",
        credential_route="xai-api-key",
        credential_name="XAI_API_KEY",
    )
    if relative_field == "executable":
        arguments["executable"] = Path("grok-fixture")
    else:
        config_path = Path("grok-canary.toml")

    with pytest.raises(CanaryError, match="absolute|path"):
        build_grok_canary_spec(
            **arguments,
            session_id=SESSION_ID,
            max_turns=1,
            max_completion_tokens=128,
            max_retries=0,
            configuration_path=config_path,
            configuration_sha256=config_digest,
        )
