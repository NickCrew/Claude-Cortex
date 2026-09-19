"""Offline qualification of the complete experiment lifecycle."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
CORPUS = REPO_ROOT / "data/model-workflow-experiment/corpus-v1.json"
SCORER = REPO_ROOT / "data/model-workflow-experiment/scorer-v1.json"


def _run(args: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "claude_ctx_py.experiment", *args],
        cwd=REPO_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


@pytest.mark.integration
def test_complete_repaired_run_reconstructs_and_scores_from_jsonl(
    tmp_path: Path,
) -> None:
    state_dir = tmp_path / "state"
    run_id = "integration-fixture-run"
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
            "AGENT_LOOPS_STATE_DIR": str(tmp_path / "agent-loops-state"),
            "MODEL_WORKFLOW_STATE_DIR": str(state_dir),
        }
    )

    fake = _run(
        [
            "fake-run",
            "--state-dir",
            str(state_dir),
            "--corpus",
            str(CORPUS),
            "--scorer",
            str(SCORER),
            "--run-id",
            run_id,
        ],
        env,
    )
    assert fake.returncode == 0, fake.stderr
    event_log = Path(json.loads(fake.stdout)["event_log"])
    fake_result = json.loads(fake.stdout)
    invocation_log = Path(fake_result["provider_invocation_log"])
    assert event_log.is_relative_to(tmp_path)
    assert invocation_log.is_relative_to(tmp_path)
    invocations = [json.loads(line) for line in invocation_log.read_text().splitlines()]
    assert [(item["stage"], item["attempt"]) for item in invocations] == [
        ("controller", 1),
        ("worker", 1),
        ("verifier", 1),
        ("repair", 2),
        ("verifier", 2),
    ]

    reconstructed = _run(
        ["reconstruct", "--events", str(event_log), "--run-id", run_id], env
    )
    assert reconstructed.returncode == 0, reconstructed.stderr
    summary = json.loads(reconstructed.stdout)
    assert summary["number_of_model_calls"] == 5
    assert summary["total_input_tokens"] == 300
    assert summary["total_output_tokens"] == 86
    assert summary["total_startup_input_tokens"] == 175
    assert summary["total_task_input_tokens"] == 125
    assert summary["calls_by_context_condition"] == {
        "cold_start": 2,
        "independent_start": 2,
        "warm_reuse": 1,
    }
    assert summary["total_estimated_cost_usd"] == pytest.approx(0.00746)
    assert summary["total_wall_clock_ms"] == 1600
    assert summary["total_model_wall_clock_ms"] == 365
    assert summary["first_pass_verified_success"] is False
    assert summary["final_verified_success"] is True
    assert summary["retry_count"] == 1
    assert summary["unsupported_completion_claim_count"] == 1
    assert summary["final_disposition"] == "accepted_after_repair"

    scored = _run(
        [
            "score",
            "--events",
            str(event_log),
            "--run-id",
            run_id,
            "--scorer",
            str(SCORER),
        ],
        env,
    )
    assert scored.returncode == 0, scored.stderr
    score = json.loads(scored.stdout)
    assert score["acceptable"] is True
    assert score["evidence_only"] is True
    assert score["scorer_version"] == "v1"

    production_ledger = tmp_path / "agent-loops-state" / "usage.jsonl"
    assert not production_ledger.exists()


@pytest.mark.integration
def test_fake_lifecycle_fails_closed_when_provider_fixture_is_missing(
    tmp_path: Path,
) -> None:
    env = os.environ.copy()
    env.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
            "AGENT_LOOPS_STATE_DIR": str(tmp_path / "agent-loops-state"),
        }
    )
    result = _run(
        [
            "fake-run",
            "--state-dir",
            str(tmp_path / "state"),
            "--corpus",
            str(CORPUS),
            "--scorer",
            str(SCORER),
            "--run-id",
            "missing-provider",
            "--fake-provider",
            str(tmp_path / "does-not-exist"),
        ],
        env,
    )
    assert result.returncode != 0
    assert "fake provider executable not found" in result.stderr
    assert not (tmp_path / "agent-loops-state" / "usage.jsonl").exists()
