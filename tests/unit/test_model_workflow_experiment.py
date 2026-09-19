"""Instrumentation-gate tests for the model workflow experiment harness."""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from claude_ctx_py.experiment.events import EventStore, reconstruct_run
from claude_ctx_py.experiment.lifecycle import run_fake_lifecycle
from claude_ctx_py.experiment.manifests import load_and_verify_manifest
from claude_ctx_py.experiment.providers import scrubbed_provider_environment
from claude_ctx_py.experiment.scorer import score_run


REPO_ROOT = Path(__file__).resolve().parents[2]
EVENT_SCHEMA = REPO_ROOT / "schemas/model-workflow-event-v1.schema.json"
CORPUS_MANIFEST = (
    REPO_ROOT / "data/model-workflow-experiment/corpus-v1.json"
)
SCORER_MANIFEST = (
    REPO_ROOT / "data/model-workflow-experiment/scorer-v1.json"
)


def _event(
    run_id: str,
    sequence: int,
    event_type: str,
    payload: dict[str, object],
) -> dict[str, object]:
    return {
        "schema_version": "1.0",
        "event_id": f"{run_id}-{sequence}",
        "run_id": run_id,
        "sequence": sequence,
        "timestamp": f"2026-09-17T12:00:{sequence:02d}Z",
        "event_type": event_type,
        "experiment_id": "instrumentation-gate",
        "workflow_version": {
            "version": "fixture-v1",
            "runner_git_sha": "a" * 40,
            "config_sha256": "b" * 64,
        },
        "task": {
            "task_id": "same-corpus-task",
            "corpus_version": "corpus-v1",
            "task_class": "mechanical_code_change",
            "difficulty": "easy",
            "repository": "fixture-repo",
            "base_sha": "c" * 40,
            "task_reference_sha256": "d" * 64,
        },
        "workflow": {
            "variant": "fake-worker-fake-verifier",
            "initiating_model": "fake-controller-v1",
            "worker_model": "fake-worker-v1",
            "verifier_models": ["fake-verifier-v1"],
        },
        "payload": payload,
    }


@pytest.mark.unit
def test_run_identity_keeps_replays_of_the_same_task_separate(tmp_path: Path) -> None:
    store = EventStore(tmp_path / "events.jsonl")
    for run_id, cost in (("run-a", 0.01), ("run-b", 0.20)):
        store.append(_event(run_id, 1, "run.started", {}))
        store.append(
            _event(
                run_id,
                2,
                "model_invocation.completed",
                {
                    "stage": "worker",
                    "model": "fake-worker-v1",
                    "model_version": "fixture-2026-09-17",
                    "provider": "fake",
                    "context_condition": "cold_start",
                    "input_tokens": 10,
                    "startup_input_tokens": 6,
                    "task_input_tokens": 4,
                    "output_tokens": 5,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                    "estimated_api_cost_usd": cost,
                    "pricing_snapshot_id": "fixture-v1",
                    "cost_derivation_status": "fixture_exact",
                    "wall_clock_ms": 20,
                    "status": "ok",
                },
            )
        )
        store.append(
            _event(
                run_id,
                3,
                "run.completed",
                {
                    "final_disposition": "accepted",
                    "verification_level": "mechanically_verified",
                },
            )
        )

    run_a = reconstruct_run(store.events("run-a"), "run-a")
    run_b = reconstruct_run(store.events("run-b"), "run-b")

    assert run_a["run_id"] == "run-a"
    assert run_b["run_id"] == "run-b"
    assert run_a["task"]["task_id"] == run_b["task"]["task_id"]
    assert run_a["total_estimated_cost_usd"] == pytest.approx(0.01)
    assert run_b["total_estimated_cost_usd"] == pytest.approx(0.20)


@pytest.mark.unit
def test_event_store_rejects_duplicate_identity_or_non_monotonic_sequence(
    tmp_path: Path,
) -> None:
    store = EventStore(tmp_path / "events.jsonl")
    first = _event("ordered-run", 1, "run.started", {})
    store.append(first)

    with pytest.raises(ValueError, match="duplicate|event_id"):
        store.append(first)

    out_of_order = _event("ordered-run", 1, "verification.completed", {})
    out_of_order["event_id"] = "ordered-run-out-of-order"
    with pytest.raises(ValueError, match="sequence|monotonic"):
        store.append(out_of_order)


@pytest.mark.unit
def test_event_store_refuses_to_append_after_corrupted_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "events.jsonl"
    path.write_text("{not-json}\n", encoding="utf-8")

    with pytest.raises(ValueError, match="invalid JSONL"):
        EventStore(path).append(_event("corrupt-run", 1, "run.started", {}))


@pytest.mark.unit
def test_reconstruction_includes_controller_accounting(tmp_path: Path) -> None:
    store = EventStore(tmp_path / "events.jsonl")
    store.append(_event("controller-run", 1, "run.started", {}))
    calls = (
        ("controller", 100, 20, 0.10),
        ("worker", 50, 10, 0.02),
        ("verifier", 25, 5, 0.01),
    )
    for sequence, (stage, input_tokens, output_tokens, cost) in enumerate(
        calls, start=2
    ):
        store.append(
            _event(
                "controller-run",
                sequence,
                "model_invocation.completed",
                {
                    "stage": stage,
                    "model": f"fake-{stage}-v1",
                    "model_version": "fixture-2026-09-17",
                    "provider": "fake",
                    "context_condition": "cold_start",
                    "input_tokens": input_tokens,
                    "startup_input_tokens": input_tokens // 2,
                    "task_input_tokens": input_tokens - input_tokens // 2,
                    "output_tokens": output_tokens,
                    "cache_read_tokens": 0,
                    "cache_write_tokens": 0,
                    "estimated_api_cost_usd": cost,
                    "pricing_snapshot_id": "fixture-v1",
                    "cost_derivation_status": "fixture_exact",
                    "wall_clock_ms": 100,
                    "status": "ok",
                },
            )
        )
    store.append(
        _event(
            "controller-run",
            5,
            "run.completed",
            {
                "final_disposition": "accepted",
                "verification_level": "mechanically_verified",
                "total_input_tokens": 999_999,
                "total_estimated_cost_usd": 999.0,
            },
        )
    )

    summary = reconstruct_run(store.events("controller-run"), "controller-run")

    assert summary["number_of_model_calls"] == 3
    assert summary["total_input_tokens"] == 175
    assert summary["total_output_tokens"] == 35
    assert summary["total_estimated_cost_usd"] == pytest.approx(0.13)
    assert summary["calls_by_stage"] == {
        "controller": 1,
        "worker": 1,
        "verifier": 1,
    }


@pytest.mark.unit
def test_event_schema_rejects_missing_run_identity_and_unknown_disposition() -> None:
    schema = json.loads(EVENT_SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    missing_identity = _event("schema-run", 1, "run.started", {})
    missing_identity.pop("run_id")
    invalid_disposition = _event(
        "schema-run",
        2,
        "run.completed",
        {
            "final_disposition": "probably_ok",
            "verification_level": "mechanically_verified",
        },
    )

    assert list(validator.iter_errors(missing_identity))
    assert list(validator.iter_errors(invalid_disposition))


@pytest.mark.unit
def test_reconstruction_preserves_unsupported_completion_claim_detail(
    tmp_path: Path,
) -> None:
    store = EventStore(tmp_path / "events.jsonl")
    store.append(_event("claim-run", 1, "run.started", {}))
    store.append(
        _event(
            "claim-run",
            2,
            "completion_claim.checked",
            {
                "supported": False,
                "reason": "claimed_work_not_present",
                "claim": "implemented requested change",
                "evidence": {"git_diff_empty": True},
            },
        )
    )
    store.append(
        _event(
            "claim-run",
            3,
            "run.completed",
            {
                "final_disposition": "rejected",
                "verification_level": "mechanically_verified",
            },
        )
    )

    summary = reconstruct_run(store.events("claim-run"), "claim-run")

    assert summary["unsupported_completion_claim_count"] == 1
    assert summary["unsupported_completion_claim_reasons"] == [
        "claimed_work_not_present"
    ]


@pytest.mark.unit
@pytest.mark.parametrize("manifest_path", [CORPUS_MANIFEST, SCORER_MANIFEST])
def test_frozen_manifest_rejects_content_changed_without_a_versioned_digest(
    tmp_path: Path, manifest_path: Path
) -> None:
    manifest = load_and_verify_manifest(manifest_path)
    assert manifest["version"] == "v1"

    changed = dict(manifest)
    changed["description"] = "content changed without refreshing integrity"
    changed_path = tmp_path / manifest_path.name
    changed_path.write_text(json.dumps(changed), encoding="utf-8")

    with pytest.raises(ValueError, match="integrity|digest|sha256"):
        load_and_verify_manifest(changed_path)


@pytest.mark.unit
def test_deterministic_fake_provider_lifecycle_is_reconstructable_and_scoreable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    provider_tripwire = tmp_path / "real-provider-was-invoked"
    for provider in ("claude", "codex", "gemini", "grok"):
        executable = fake_bin / provider
        executable.write_text(
            "#!/usr/bin/env bash\n"
            f"touch '{provider_tripwire}'\n"
            "exit 97\n",
            encoding="utf-8",
        )
        executable.chmod(0o755)
    monkeypatch.setenv("HOME", str(fake_home))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg-state"))
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ['PATH']}")

    result = run_fake_lifecycle(
        state_dir=tmp_path / "state",
        corpus_manifest=CORPUS_MANIFEST,
        scorer_manifest=SCORER_MANIFEST,
        run_id="fixture-complete-run",
    )
    event_log = Path(result["event_log"])
    assert event_log.is_relative_to(tmp_path)
    assert not provider_tripwire.exists()
    store = EventStore(event_log)
    events = store.events("fixture-complete-run")

    schema = json.loads(EVENT_SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    for event in events:
        validator.validate(event)

    event_types = [event["event_type"] for event in events]
    assert event_types[0] == "run.started"
    assert event_types[-1] == "run.completed"
    assert "completion_claim.checked" in event_types
    assert "repair.requested" in event_types
    assert "verification.completed" in event_types

    for event in events:
        assert event["run_id"] == "fixture-complete-run"
        if event["event_type"] == "model_invocation.completed":
            assert event["payload"]["provider"] == "fake"
            assert str(event["payload"]["model"]).startswith("fake-")

    summary = reconstruct_run(events, "fixture-complete-run")
    scorer = load_and_verify_manifest(SCORER_MANIFEST)
    score = score_run(summary, scorer)
    metadata_changed = copy.deepcopy(summary)
    metadata_changed["workflow"] = {
        "variant": "different-variant",
        "initiating_model": "different-controller",
        "worker_model": "different-worker",
        "verifier_models": ["different-verifier"],
    }
    metadata_changed_score = score_run(metadata_changed, scorer)

    assert summary["first_pass_verified_success"] is False
    assert summary["final_verified_success"] is True
    assert summary["unsupported_completion_claim_count"] == 1
    assert summary["final_disposition"] == "accepted_after_repair"
    assert summary["number_of_model_calls"] >= 4
    assert summary["retry_count"] == 1
    assert summary["circuit_breaker_count"] == 0
    assert summary["human_intervention_required"] is False
    assert summary["total_input_tokens"] > 0
    assert summary["total_output_tokens"] > 0
    assert summary["total_wall_clock_ms"] > 0
    assert summary["calls_by_stage"]["controller"] >= 1
    assert score["acceptable"] is True
    assert score["scorer_version"] == "v1"
    assert metadata_changed_score == score

    final_evidence = Path(result["run_dir"]) / "verification-final.json"
    final_evidence.write_text(
        '{"artifact_exists":true,"check":"expected-file","exit_code":9}\n',
        encoding="utf-8",
    )
    corrupted_score = score_run(summary, scorer)
    assert corrupted_score["acceptable"] is False
    assert "objective_check_1_digest_mismatch" in corrupted_score["reasons"]


@pytest.mark.unit
def test_scorer_uses_final_chronological_verification(tmp_path: Path) -> None:
    result = run_fake_lifecycle(
        state_dir=tmp_path / "state",
        corpus_manifest=CORPUS_MANIFEST,
        scorer_manifest=SCORER_MANIFEST,
        run_id="pass-then-fail",
    )
    store = EventStore(Path(result["event_log"]))
    events = store.events("pass-then-fail")
    final = copy.deepcopy(
        next(event for event in reversed(events) if event["event_type"] == "verification.completed")
    )
    final["payload"] = {
        "attempt": 3,
        "verified": False,
        "verification_level": "mechanically_verified",
        "independent": True,
        "checks": [],
    }
    events.insert(-1, final)
    for sequence, event in enumerate(events, start=1):
        event["sequence"] = sequence
        event["event_id"] = f"pass-then-fail:{sequence:03d}"
        event["timestamp"] = f"2026-09-17T12:01:{sequence:02d}Z"
    summary = reconstruct_run(events, "pass-then-fail")
    score = score_run(summary, load_and_verify_manifest(SCORER_MANIFEST))

    assert score["acceptable"] is False
    assert "final_verification_failed" in score["reasons"]


@pytest.mark.unit
def test_fake_provider_environment_scrubs_provider_and_cloud_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "secret")
    monkeypatch.setenv("OPENAI_API_KEY", "secret")
    monkeypatch.setenv("PATH", "/usr/bin")

    environment = scrubbed_provider_environment()

    assert environment["PATH"] == "/usr/bin"
    assert "ANTHROPIC_API_KEY" not in environment
    assert "AWS_ACCESS_KEY_ID" not in environment
    assert "OPENAI_API_KEY" not in environment
