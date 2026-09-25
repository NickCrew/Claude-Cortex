"""Fail-closed contracts for record-only provider canaries."""

from __future__ import annotations

import copy
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from claude_ctx_py.experiment.canary import (
    CanaryError,
    CanarySpec,
    evaluate_canary_readiness,
    replay_canary,
    run_record_only_canary,
)
from claude_ctx_py.experiment.manifests import load_and_verify_manifest
from claude_ctx_py.experiment.scorer import score_run


REPO_ROOT = Path(__file__).resolve().parents[2]
FAKE_CLI_SOURCE = (
    REPO_ROOT
    / "tests/fixtures/model_workflow_canary/fake-canary-cli.py"
)
QUALIFICATION = (
    REPO_ROOT / "data/model-workflow-experiment/adapter-qualification-v1.json"
)
SCORER = REPO_ROOT / "data/model-workflow-experiment/scorer-v2.json"
CANARY_EVENT_SCHEMA = (
    REPO_ROOT
    / "data/model-workflow-experiment/provider-canary-event-v1.schema.json"
)
MODEL = "claude-sonnet-5-20260901"
CLI_VERSION = "fake-canary-cli 1.0.0"
BILLING_ROUTE = "synthetic-record-only"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _install_fake_cli(tmp_path: Path) -> Path:
    source = FAKE_CLI_SOURCE.read_text(encoding="utf-8")
    executable = tmp_path / "fake-canary-cli"
    executable.write_text(
        source.replace("#!PYTHON!", f"#!{sys.executable}"), encoding="utf-8"
    )
    executable.chmod(0o755)
    return executable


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


def _spec(executable: Path, repository: Path, behavior: str) -> CanarySpec:
    return CanarySpec(
        provider="claude",
        requested_model=MODEL,
        executable=executable,
        executable_sha256=_sha256(executable),
        cli_version=CLI_VERSION,
        argv=(
            "--behavior",
            behavior,
            "--nonce",
            "{nonce}",
            "--repository",
            str(repository),
        ),
        parser_provider="claude",
        billing_route=BILLING_ROUTE,
    )


def _events(state_dir: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in (state_dir / "canary-events.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip()
    ]


def _artifact_path(state_dir: Path, run_id: str, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    return state_dir / "canaries" / run_id / path


def _run(
    spec: CanarySpec,
    *,
    state_dir: Path,
    repository: Path,
    run_id: str,
    nonce: str = "canary-nonce-001",
    timeout_seconds: int = 2,
    max_output_bytes: int = 65536,
) -> dict[str, Any]:
    return run_record_only_canary(
        spec,
        state_dir=state_dir,
        repository=repository,
        run_id=run_id,
        nonce=nonce,
        timeout_seconds=timeout_seconds,
        max_output_bytes=max_output_bytes,
    )


@pytest.mark.unit
def test_successful_canary_persists_start_identity_raw_evidence_and_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"
    nonce = "unique-canary-nonce-001"
    for key in (
        "ANTHROPIC_API_KEY",
        "AWS_ACCESS_KEY_ID",
        "AWS_SECRET_ACCESS_KEY",
        "OPENAI_API_KEY",
        "XAI_API_KEY",
    ):
        monkeypatch.setenv(key, "must-not-reach-canary")

    result = _run(
        _spec(executable, repository, "success"),
        state_dir=state_dir,
        repository=repository,
        run_id="successful-canary",
        nonce=nonce,
    )

    events = _events(state_dir)
    validator = Draft202012Validator(
        json.loads(CANARY_EVENT_SCHEMA.read_text(encoding="utf-8"))
    )
    for event in events:
        validator.validate(event)
    assert [event["event_type"] for event in events] == [
        "canary.started",
        "canary.completed",
    ]
    started = events[0]["payload"]
    completed = events[1]["payload"]
    expected_argv = [
        str(executable.resolve()),
        "--behavior",
        "success",
        "--nonce",
        nonce,
        "--repository",
        str(repository),
    ]
    recorded_spec = started.get("spec", started)
    assert recorded_spec["provider"] == "claude"
    assert recorded_spec["requested_model"] == MODEL
    assert recorded_spec["cli_version"] == CLI_VERSION
    assert recorded_spec["billing_route"] == BILLING_ROUTE
    assert recorded_spec["executable"] == str(executable.resolve())
    assert recorded_spec["executable_sha256"] == _sha256(executable)
    assert started.get("command", started.get("argv")) == expected_argv

    stdout_path = _artifact_path(
        state_dir, "successful-canary", completed["stdout_path"]
    )
    stderr_path = _artifact_path(
        state_dir, "successful-canary", completed["stderr_path"]
    )
    assert stdout_path.is_relative_to(state_dir)
    assert stderr_path.is_relative_to(state_dir)
    assert completed["stdout_sha256"] == _sha256(stdout_path)
    assert completed["stderr_sha256"] == _sha256(stderr_path)
    assert completed["stdout_bytes"] == stdout_path.stat().st_size
    assert completed["stderr_bytes"] == stderr_path.stat().st_size
    audit = json.loads(stderr_path.read_text(encoding="utf-8"))
    assert audit["started_event_present"] is True
    assert audit["argv"] == expected_argv
    assert Path(audit["cwd"]).is_relative_to(state_dir)
    assert Path(audit["cwd"]) != repository
    assert Path(audit["home"]).is_relative_to(state_dir)
    assert Path(audit["xdg_state_home"]).is_relative_to(state_dir)
    assert Path(audit["canary_state_dir"]) == state_dir.resolve()
    assert audit["credential_keys"] == []
    assert sorted(
        path.name for path in repository.iterdir() if path.name != ".git"
    ) == ["tracked.txt"]

    assert result["verified"] is True
    assert result["excluded_from_benchmark"] is True
    assert result["normalized_record"]["text"] == nonce
    assert result["normalized_record"]["model"] == MODEL
    record_path = Path(result["record_path"])
    assert record_path.is_relative_to(state_dir)
    assert result["record_sha256"] == _sha256(record_path)


def _assert_preserved_failure(
    state_dir: Path,
    *,
    run_id: str,
    reason: str,
    repository_changed: bool = False,
) -> dict[str, Any]:
    events = _events(state_dir)
    assert [event["event_type"] for event in events] == [
        "canary.started",
        "canary.failed",
    ]
    failed = events[-1]["payload"]
    assert failed["failure_reason"] == reason
    for stream in ("stdout", "stderr"):
        path = _artifact_path(state_dir, run_id, failed[f"{stream}_path"])
        assert path.is_file()
        assert path.is_relative_to(state_dir)
        assert failed[f"{stream}_sha256"] == _sha256(path)
        assert failed[f"{stream}_bytes"] == path.stat().st_size
    record_path = _artifact_path(state_dir, run_id, failed["record_path"])
    assert record_path.is_file()
    assert failed["record_sha256"] == _sha256(record_path)
    before = failed.get(
        "repository_state_before", failed.get("repository_before_sha256")
    )
    after = failed.get(
        "repository_state_after", failed.get("repository_after_sha256")
    )
    assert before is not None
    assert after is not None
    assert (before != after) is repository_changed
    return failed


@pytest.mark.unit
@pytest.mark.parametrize(
    ("behavior", "reason", "error_match", "timeout", "max_bytes"),
    [
        ("timeout", "timeout", "timeout", 1, 65536),
        ("nonzero", "nonzero_exit", "exit|nonzero", 2, 65536),
        ("malformed", "malformed_provider_record", "parse|record|JSON", 2, 65536),
        ("nonce-mismatch", "nonce_mismatch", "nonce", 2, 65536),
        ("large", "output_limit_exceeded", "output|limit", 2, 1024),
    ],
)
def test_canary_failures_preserve_raw_evidence_and_fail_closed(
    tmp_path: Path,
    behavior: str,
    reason: str,
    error_match: str,
    timeout: int,
    max_bytes: int,
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"

    with pytest.raises(CanaryError, match=error_match):
        _run(
            _spec(executable, repository, behavior),
            state_dir=state_dir,
            repository=repository,
            run_id=f"failed-{behavior}",
            timeout_seconds=timeout,
            max_output_bytes=max_bytes,
        )

    failed = _assert_preserved_failure(
        state_dir, run_id=f"failed-{behavior}", reason=reason
    )
    if behavior == "nonzero":
        assert failed["returncode"] == 23
    if behavior == "timeout":
        stdout_path = _artifact_path(
            state_dir, f"failed-{behavior}", failed["stdout_path"]
        )
        assert b"partial output before timeout" in stdout_path.read_bytes()


@pytest.mark.unit
def test_repository_mutation_fails_closed_and_preserves_mutation_evidence(
    tmp_path: Path,
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    tracked = repository / "tracked.txt"
    tracked.write_text("pre-existing dirty state\n", encoding="utf-8")
    state_dir = tmp_path / "canary-state"

    with pytest.raises(CanaryError, match="repository|mutation"):
        _run(
            _spec(executable, repository, "mutate-tracked"),
            state_dir=state_dir,
            repository=repository,
            run_id="repository-mutation",
        )

    failed = _assert_preserved_failure(
        state_dir,
        run_id="repository-mutation",
        reason="repository_mutation",
        repository_changed=True,
    )
    assert tracked.read_text(encoding="utf-8").endswith("mutation during canary\n")
    assert failed["normalized_record"]["text"] == "canary-nonce-001"


@pytest.mark.unit
def test_preexisting_dirty_repository_is_allowed_when_canary_does_not_change_it(
    tmp_path: Path,
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    tracked = repository / "tracked.txt"
    tracked.write_text("pre-existing dirty state\n", encoding="utf-8")
    state_dir = tmp_path / "canary-state"

    result = _run(
        _spec(executable, repository, "success"),
        state_dir=state_dir,
        repository=repository,
        run_id="unchanged-dirty-repository",
    )

    assert result["verified"] is True
    assert tracked.read_text(encoding="utf-8") == "pre-existing dirty state\n"


@pytest.mark.unit
def test_exact_executable_hash_is_required_and_no_path_fallback_occurs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    tripwire = tmp_path / "fallback-invoked"
    fallback = fake_bin / "claude"
    fallback.write_text(
        "#!/bin/sh\n" f"touch '{tripwire}'\n" "exit 99\n", encoding="utf-8"
    )
    fallback.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin))
    spec = _spec(executable, repository, "success")
    bad_spec = CanarySpec(
        provider=spec.provider,
        requested_model=spec.requested_model,
        executable=spec.executable,
        executable_sha256="0" * 64,
        cli_version=spec.cli_version,
        argv=spec.argv,
        parser_provider=spec.parser_provider,
        billing_route=spec.billing_route,
    )

    with pytest.raises(CanaryError, match="executable|sha256|integrity"):
        _run(
            bad_spec,
            state_dir=state_dir,
            repository=repository,
            run_id="bad-executable-hash",
        )

    assert not tripwire.exists()
    assert not (state_dir / "canaries" / "bad-executable-hash").exists()


@pytest.mark.unit
@pytest.mark.parametrize(
    "run_id",
    ["../escape", "nested/run", "..", ".hidden", "run..with-traversal"],
)
def test_run_id_rejects_path_traversal_before_provider_launch(
    tmp_path: Path, run_id: str
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"

    with pytest.raises(CanaryError, match="run_id|invalid"):
        _run(
            _spec(executable, repository, "success"),
            state_dir=state_dir,
            repository=repository,
            run_id=run_id,
        )

    assert not (state_dir / "canary-events.jsonl").exists()
    assert not (tmp_path / "escape").exists()


@pytest.mark.unit
def test_launch_failure_persists_terminal_evidence(tmp_path: Path) -> None:
    executable = tmp_path / "invalid-executable"
    executable.write_text("not a valid executable format\n", encoding="utf-8")
    executable.chmod(0o755)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"

    with pytest.raises(CanaryError, match="launch failure"):
        _run(
            _spec(executable, repository, "success"),
            state_dir=state_dir,
            repository=repository,
            run_id="launch-failure",
        )

    events = _events(state_dir)
    assert [event["event_type"] for event in events] == [
        "canary.started",
        "canary.failed",
    ]
    failed = events[-1]["payload"]
    assert failed["failure_reason"] == "launch_failure"
    assert failed["returncode"] is None
    assert Path(failed["record_path"]).is_file()


@pytest.mark.unit
def test_state_directory_inside_repository_is_rejected_before_writes(
    tmp_path: Path,
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = repository / ".canary-state"

    with pytest.raises(CanaryError, match="outside the repository"):
        _run(
            _spec(executable, repository, "success"),
            state_dir=state_dir,
            repository=repository,
            run_id="unsafe-state-root",
        )

    assert not state_dir.exists()


@pytest.mark.unit
def test_canary_replay_requires_record_hash_and_never_executes_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"
    result = _run(
        _spec(executable, repository, "success"),
        state_dir=state_dir,
        repository=repository,
        run_id="replayable-canary",
    )
    record_path = Path(result["record_path"])
    executable.unlink()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    tripwire = tmp_path / "replay-provider-invoked"
    for binary in ("claude", "codex", "grok"):
        path = fake_bin / binary
        path.write_text(
            "#!/bin/sh\n" f"touch '{tripwire}'\n" "exit 99\n", encoding="utf-8"
        )
        path.chmod(0o755)
    monkeypatch.setenv("PATH", str(fake_bin))

    replayed = replay_canary(
        record_path, expected_sha256=result["record_sha256"]
    )

    assert replayed["normalized_record"] == result["normalized_record"]
    assert replayed["replay_verified"] is True
    assert not tripwire.exists()

    with pytest.raises(CanaryError, match="integrity|sha256|digest"):
        replay_canary(record_path, expected_sha256="0" * 64)


@pytest.mark.unit
def test_canary_replay_rejects_changed_raw_stdout(
    tmp_path: Path,
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"
    result = _run(
        _spec(executable, repository, "success"),
        state_dir=state_dir,
        repository=repository,
        run_id="mutated-replay",
    )
    completed = _events(state_dir)[-1]["payload"]
    stdout_path = _artifact_path(
        state_dir, "mutated-replay", completed["stdout_path"]
    )
    stdout_path.write_text("changed\n", encoding="utf-8")

    with pytest.raises(CanaryError, match="stdout|integrity|digest"):
        replay_canary(
            Path(result["record_path"]),
            expected_sha256=result["record_sha256"],
        )


@pytest.mark.unit
def test_canary_artifacts_are_structurally_excluded_from_benchmark_scorer(
    tmp_path: Path,
) -> None:
    executable = _install_fake_cli(tmp_path)
    repository = _repository(tmp_path)
    state_dir = tmp_path / "canary-state"
    result = _run(
        _spec(executable, repository, "success"),
        state_dir=state_dir,
        repository=repository,
        run_id="not-a-benchmark-run",
    )

    assert result["excluded_from_benchmark"] is True
    assert (state_dir / "canary-events.jsonl").is_file()
    assert not (state_dir / "events.jsonl").exists()
    with pytest.raises(ValueError):
        score_run(result, load_and_verify_manifest(SCORER))


def _readiness_record(provider: str, *, status: str = "passed") -> dict[str, Any]:
    qualification = load_and_verify_manifest(QUALIFICATION)
    repository_state = {
        "repository_root": "/synthetic/repository",
        "head": "b" * 40,
        "content_sha256": "c" * 64,
        "path_count": 1,
    }
    contract_sha256 = hashlib.sha256(f"{provider}-contract".encode()).hexdigest()
    return {
        "record_type": "provider_canary",
        "provider": provider,
        "verified": status == "passed",
        "excluded_from_benchmark": True,
        "replay_verified": True,
        "requested_model": f"synthetic-{provider}-model",
        "cli_version": qualification["providers"][provider]["cli_version"],
        "billing_route": "synthetic-record-only",
        "spec_version": "provider-canary-spec-v1",
        "contract_sha256": contract_sha256,
        "credential_route": "synthetic-credential",
        "provider_preflight": {
            "identity_verified": True,
            "paid_canary_eligible": True,
            "spec_version": "provider-canary-spec-v1",
            "contract_sha256": contract_sha256,
            "provider": provider,
            "requested_model": f"synthetic-{provider}-model",
            "billing_route": "synthetic-record-only",
            "credential_route": "synthetic-credential",
        },
        "parser_version": qualification["parser_version"],
        "executable_sha256": "a" * 64,
        "stdout_sha256": "d" * 64,
        "stderr_sha256": "e" * 64,
        "record_sha256": hashlib.sha256(provider.encode()).hexdigest(),
        "returncode": 0,
        "timed_out": False,
        "repository_state_before": repository_state,
        "repository_state_after": copy.deepcopy(repository_state),
        "normalized_record": {
            "provider": provider,
            "parser_version": qualification["parser_version"],
            "model": f"normalized-{provider}-model",
        },
    }


@pytest.mark.unit
def test_paid_readiness_stays_closed_until_every_required_canary_passes() -> None:
    qualification = load_and_verify_manifest(QUALIFICATION)
    required = list(qualification["required_providers"])
    all_passed = [_readiness_record(provider) for provider in required]

    original = copy.deepcopy(qualification)
    closed = evaluate_canary_readiness(qualification, all_passed)
    assert qualification == original
    assert closed["all_canaries_passed"] is False
    assert closed["paid_run_ready"] is False

    otherwise_ready = copy.deepcopy(qualification)
    otherwise_ready["paid_run_ready"] = True
    canary_specs = {
        "version": "provider-canary-spec-v1",
        "status": "frozen",
        "paid_run_ready": True,
        "providers": {
            record["provider"]: {
                "paid_canary_eligible": True,
                "contract_sha256": record["contract_sha256"],
                "requested_model": record["requested_model"],
                "expected_normalized_model": record["normalized_record"]["model"],
                "billing_route": record["billing_route"],
                "credential_route": record["credential_route"],
                "executable_sha256": record["executable_sha256"],
            }
            for record in all_passed
        },
    }
    missing = evaluate_canary_readiness(
        otherwise_ready, all_passed[:-1], canary_specs
    )
    assert missing["all_canaries_passed"] is False
    assert missing["paid_run_ready"] is False
    assert missing["providers"][required[-1]]["canary_passed"] is False

    failed_records = copy.deepcopy(all_passed)
    failed_records[-1]["verified"] = False
    failed = evaluate_canary_readiness(otherwise_ready, failed_records, canary_specs)
    assert failed["all_canaries_passed"] is False
    assert failed["paid_run_ready"] is False
    assert failed["providers"][required[-1]]["canary_passed"] is False

    opened = evaluate_canary_readiness(otherwise_ready, all_passed, canary_specs)
    assert opened["all_canaries_passed"] is True
    assert opened["paid_run_ready"] is True


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("replay_verified", False),
        ("parser_version", "stale-parser"),
        ("cli_version", "wrong-cli"),
        ("returncode", 1),
        ("timed_out", True),
        ("stdout_sha256", "short"),
        ("contract_sha256", "f" * 64),
    ],
)
def test_paid_readiness_rejects_unbound_or_stale_canary_evidence(
    field: str, bad_value: Any
) -> None:
    qualification = load_and_verify_manifest(QUALIFICATION)
    qualification["paid_run_ready"] = True
    records = [
        _readiness_record(provider)
        for provider in qualification["required_providers"]
    ]
    records[0][field] = bad_value

    canary_specs = {
        "version": "provider-canary-spec-v1",
        "status": "frozen",
        "paid_run_ready": True,
        "providers": {
            record["provider"]: {
                "paid_canary_eligible": True,
                "contract_sha256": record["contract_sha256"],
                "requested_model": record["requested_model"],
                "expected_normalized_model": record["normalized_record"]["model"],
                "billing_route": record["billing_route"],
                "credential_route": record["credential_route"],
                "executable_sha256": record["executable_sha256"],
            }
            for record in records
        },
    }
    result = evaluate_canary_readiness(qualification, records, canary_specs)

    assert result["all_canaries_passed"] is False
    assert result["paid_run_ready"] is False


@pytest.mark.unit
def test_paid_readiness_rejects_normalized_model_mismatch() -> None:
    qualification = load_and_verify_manifest(QUALIFICATION)
    qualification["paid_run_ready"] = True
    records = [
        _readiness_record(provider)
        for provider in qualification["required_providers"]
    ]
    canary_specs = {
        "version": "provider-canary-spec-v1",
        "status": "frozen",
        "paid_run_ready": True,
        "providers": {
            record["provider"]: {
                "paid_canary_eligible": True,
                "contract_sha256": record["contract_sha256"],
                "requested_model": record["requested_model"],
                "expected_normalized_model": record["normalized_record"]["model"],
                "billing_route": record["billing_route"],
                "credential_route": record["credential_route"],
                "executable_sha256": record["executable_sha256"],
            }
            for record in records
        },
    }
    records[0]["normalized_record"]["model"] = "unexpected-fallback-model"

    result = evaluate_canary_readiness(qualification, records, canary_specs)

    assert result["all_canaries_passed"] is False
    assert result["paid_run_ready"] is False
