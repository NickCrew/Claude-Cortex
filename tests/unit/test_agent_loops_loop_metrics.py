"""Unit tests for the agent-loops usage ledger and metrics CLI."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
METRICS_PATH = REPO_ROOT / "skills/agent-loops/scripts/loop-metrics.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("loop_metrics", METRICS_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["loop_metrics"] = module
    spec.loader.exec_module(module)
    return module


metrics = _load()


@pytest.fixture()
def ledger(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("AGENT_LOOPS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.delenv("AGENT_LOOPS_SESSION", raising=False)
    return tmp_path / "state" / "usage.jsonl"


def _rows(ledger: Path) -> list[dict]:
    return [
        json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines()
    ]


# --- Location -----------------------------------------------------------------


@pytest.mark.unit
def test_state_dir_prefers_explicit_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_LOOPS_STATE_DIR", str(tmp_path / "explicit"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    assert metrics.state_dir() == tmp_path / "explicit"


@pytest.mark.unit
def test_state_dir_falls_back_to_xdg_then_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("AGENT_LOOPS_STATE_DIR", raising=False)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "xdg"))
    assert metrics.state_dir() == tmp_path / "xdg" / "agent-loops"

    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    assert metrics.state_dir() == Path.home() / ".local" / "state" / "agent-loops"


# --- Provider usage extraction ------------------------------------------------


@pytest.mark.unit
def test_claude_usage_extraction_sums_every_input_bucket() -> None:
    payload = json.dumps(
        {
            "result": "## Code Review: x",
            "total_cost_usd": 0.1096928,
            "usage": {
                "input_tokens": 2,
                "cache_read_input_tokens": 12368,
                "cache_creation_input_tokens": 100,
                "output_tokens": 7138,
                "output_tokens_details": {"thinking_tokens": 40},
            },
        }
    )
    out = metrics.usage_from_claude_json(payload)
    assert out["tokens"]["total_input"] == 2 + 12368 + 100
    assert out["tokens"]["output"] == 7138
    assert out["tokens"]["reasoning"] == 40
    assert out["cost_usd"] == pytest.approx(0.109693, abs=1e-6)


@pytest.mark.unit
def test_claude_usage_extraction_tolerates_non_json() -> None:
    assert metrics.usage_from_claude_json("## Code Review: plain text") == {}


@pytest.mark.unit
def test_codex_usage_extraction_reads_turn_completed() -> None:
    payload = "\n".join(
        [
            '{"type":"thread.started"}',
            '{"type":"item.completed"}',
            '{"type":"turn.completed","usage":{"input_tokens":25919,'
            '"cached_input_tokens":100,"cache_write_input_tokens":7,'
            '"output_tokens":5,"reasoning_output_tokens":2}}',
        ]
    )
    out = metrics.usage_from_codex_jsonl(payload)
    # Codex counts cached tokens inside input_tokens, so total_input is not a sum.
    assert out["tokens"]["total_input"] == 25919
    assert out["tokens"]["cache_read"] == 100
    assert out["tokens"]["reasoning"] == 2
    assert "cost_usd" not in out


@pytest.mark.unit
def test_codex_usage_extraction_ignores_events_without_usage() -> None:
    assert metrics.usage_from_codex_jsonl('{"type":"turn.started"}') == {}


# --- Artifact parsing ---------------------------------------------------------


@pytest.mark.unit
def test_parse_artifact_reads_findings_verdict_and_cycle(tmp_path: Path) -> None:
    artifact = tmp_path / "review.md"
    artifact.write_text(
        "## Code Review: demo\n"
        "**Iteration:** 2 of 3\n"
        "### Summary\n"
        "- P0: 0 findings (MUST fix)\n"
        "- P1: 1 finding (MUST fix)\n"
        "- P2: 3 findings (file issues)\n"
        "- P3: 0 findings (file issues)\n"
        "- **Verdict:** PASS WITH ISSUES\n",
        encoding="utf-8",
    )
    parsed = metrics.parse_artifact(artifact)
    assert parsed["findings"] == {"P0": 0, "P1": 1, "P2": 3, "P3": 0}
    assert parsed["verdict"] == "PASS WITH ISSUES"
    assert parsed["cycle"] == 2
    assert parsed["cycle_max"] == 3


@pytest.mark.unit
def test_parse_artifact_returns_empty_for_missing_file(tmp_path: Path) -> None:
    assert metrics.parse_artifact(tmp_path / "nope.md") == {}


# --- record / close -----------------------------------------------------------


@pytest.mark.unit
def test_record_appends_row_with_usage_and_findings(
    ledger: Path, tmp_path: Path
) -> None:
    usage = tmp_path / "usage.json"
    usage.write_text(
        json.dumps(
            {
                "result": "x",
                "total_cost_usd": 0.25,
                "usage": {"input_tokens": 10, "output_tokens": 20},
            }
        ),
        encoding="utf-8",
    )
    artifact = tmp_path / "review.md"
    artifact.write_text(
        "**Iteration:** 1 of 3\n- P2: 2 findings\n- **Verdict:** CLEAN\n",
        encoding="utf-8",
    )

    assert (
        metrics.main(
            [
                "record",
                "--session",
                "s1",
                "--loop",
                "code-review",
                "--provider",
                "claude",
                "--model",
                "sonnet",
                "--effort",
                "xhigh",
                "--duration",
                "42.5",
                "--usage-file",
                str(usage),
                "--artifact",
                str(artifact),
            ]
        )
        == 0
    )

    (row,) = _rows(ledger)
    assert row["kind"] == "invocation"
    assert row["session"] == "s1"
    assert row["provider"] == "claude"
    assert row["duration_s"] == 42.5
    assert row["tokens"]["output"] == 20
    assert row["cost_usd"] == 0.25
    assert row["findings"]["P2"] == 2
    assert row["verdict"] == "CLEAN"
    assert row["cycle"] == 1
    assert row["artifact"] == "review.md"


@pytest.mark.unit
def test_record_defaults_session_to_environment(
    ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_LOOPS_SESSION", "from-env")
    metrics.main(["record", "--loop", "test-audit", "--provider", "codex"])
    assert _rows(ledger)[0]["session"] == "from-env"


@pytest.mark.unit
def test_record_carries_experiment_run_identity_from_environment(
    ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("MODEL_WORKFLOW_RUN_ID", "run-variant-e-001")
    metrics.main(["record", "--loop", "test-audit", "--provider", "codex"])
    assert _rows(ledger)[0]["run_id"] == "run-variant-e-001"


@pytest.mark.unit
def test_close_records_breaker_and_deferred_counts(ledger: Path) -> None:
    metrics.main(
        [
            "close",
            "--session",
            "s1",
            "--loop",
            "code-review",
            "--cycles",
            "2",
            "--outcome",
            "rejected",
            "--breaker-fired",
            "--breaker-reason",
            "turn budget spent",
            "--deferred-p2",
            "3",
            "--deferred-p3",
            "5",
        ]
    )
    (row,) = _rows(ledger)
    assert row["kind"] == "loop_close"
    assert row["breaker"] == "fired"
    assert row["cycles"] == 2
    assert row["outcome"] == "rejected"
    assert row["deferred"] == {"P2": 3, "P3": 5}


@pytest.mark.unit
def test_close_without_breaker_is_marked_clean(ledger: Path) -> None:
    metrics.main(
        [
            "close",
            "--session",
            "s1",
            "--loop",
            "test-audit",
            "--cycles",
            "1",
            "--outcome",
            "accepted",
        ]
    )
    row = _rows(ledger)[0]
    assert row["breaker"] == "clean"
    # An unattended loop still records the fact explicitly, so a missing value
    # never has to be read as either "no human" or "nobody wrote it down".
    assert row["human"] == "none"


# --- Aggregation --------------------------------------------------------------


@pytest.mark.unit
def test_aggregate_totals_across_providers_and_loops() -> None:
    rows = [
        {
            "kind": "invocation",
            "loop": "code-review",
            "provider": "claude",
            "tokens": {"total_input": 100, "output": 10, "cache_read": 60},
            "cost_usd": 0.5,
            "duration_s": 12,
            "status": "ok",
            "findings": {"P0": 0, "P1": 1, "P2": 2, "P3": 0},
        },
        {
            "kind": "invocation",
            "loop": "test-audit",
            "provider": "codex",
            "tokens": {"total_input": 200, "output": 20},
            "duration_s": 8,
            "status": "ok",
            "findings": {"P0": 0, "P1": 0, "P2": 1, "P3": 4},
        },
        {"kind": "loop_close", "loop": "code-review", "cycles": 3, "breaker": "fired"},
    ]
    agg = metrics.aggregate(rows)
    totals = agg["totals"]
    assert totals["invocations"] == 2
    assert totals["input"] == 300
    assert totals["output"] == 30
    assert totals["findings"] == {"P0": 0, "P1": 1, "P2": 3, "P3": 4}
    assert totals["breakers"] == 1
    # Codex reported no cost, so the total is a floor rather than exact.
    assert totals["cost_known"] is False
    assert agg["by_loop"]["code-review"]["cycles"] == 3
    assert agg["by_provider"]["codex"]["total_input"] == 200


@pytest.mark.unit
def test_aggregate_counts_non_ok_status_as_failure() -> None:
    rows = [
        {"kind": "invocation", "provider": "claude", "status": "timeout", "tokens": {}}
    ]
    assert metrics.aggregate(rows)["totals"]["failures"] == 1


# --- Filtering ----------------------------------------------------------------


@pytest.mark.unit
def test_filters_narrow_by_session_provider_and_last(ledger: Path) -> None:
    for session, provider in (("a", "claude"), ("a", "codex"), ("b", "claude")):
        metrics.main(
            [
                "record",
                "--session",
                session,
                "--loop",
                "code-review",
                "--provider",
                provider,
            ]
        )

    rows = list(metrics.read_rows())
    assert len(rows) == 3

    args = metrics.build_parser().parse_args(["list", "--session", "a"])
    assert len(metrics.filter_rows(rows, args)) == 2

    args = metrics.build_parser().parse_args(["list", "--all", "--provider", "claude"])
    assert len(metrics.filter_rows(rows, args)) == 2

    args = metrics.build_parser().parse_args(["list", "--all", "--last", "1"])
    assert len(metrics.filter_rows(rows, args)) == 1


@pytest.mark.unit
def test_since_filter_excludes_older_rows(ledger: Path) -> None:
    metrics.append_row(
        {
            "kind": "invocation",
            "ts": "2020-01-01T00:00:00Z",
            "session": "old",
            "provider": "claude",
        }
    )
    metrics.main(
        ["record", "--session", "new", "--loop", "code-review", "--provider", "claude"]
    )

    args = metrics.build_parser().parse_args(["list", "--all", "--since", "1d"])
    kept = metrics.filter_rows(metrics.read_rows(), args)
    assert [row["session"] for row in kept] == ["new"]


@pytest.mark.unit
def test_relative_since_units_are_understood() -> None:
    for value in ("12h", "7d", "2w", "3m"):
        assert metrics._parse_since(value) is not None


# --- Reporting ----------------------------------------------------------------


@pytest.mark.unit
def test_summary_marks_cost_as_a_floor_when_a_provider_omits_it() -> None:
    rows = [
        {
            "kind": "invocation",
            "loop": "code-review",
            "provider": "claude",
            "tokens": {"total_input": 10, "output": 1},
            "cost_usd": 0.5,
            "status": "ok",
        },
        {
            "kind": "invocation",
            "loop": "test-audit",
            "provider": "codex",
            "tokens": {"total_input": 20, "output": 2},
            "status": "ok",
        },
    ]
    text = metrics.format_summary(metrics.aggregate(rows), "this session")
    assert "$0.50+" in text


@pytest.mark.unit
def test_summary_is_explicit_when_nothing_was_recorded() -> None:
    assert "No agent-loops activity" in metrics.format_summary(
        metrics.aggregate([]), "this session"
    )


@pytest.mark.unit
def test_list_marks_a_fired_breaker(ledger: Path) -> None:
    rows = [
        {
            "kind": "loop_close",
            "ts": "2026-09-15T21:51:00Z",
            "loop": "code-review",
            "cycles": 2,
            "breaker": "fired",
            "breaker_reason": "turn budget spent",
        }
    ]
    assert "BREAKER" in metrics.format_list(rows)


# --- Prune --------------------------------------------------------------------


@pytest.mark.unit
def test_prune_dry_run_keeps_every_row(
    ledger: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    metrics.append_row(
        {"kind": "invocation", "ts": "2020-01-01T00:00:00Z", "provider": "claude"}
    )
    metrics.main(["prune", "--older-than", "1d", "--dry-run"])
    assert "Would drop 1" in capsys.readouterr().out
    assert len(_rows(ledger)) == 1


@pytest.mark.unit
def test_prune_drops_rows_past_the_cutoff(ledger: Path) -> None:
    metrics.append_row(
        {"kind": "invocation", "ts": "2020-01-01T00:00:00Z", "provider": "claude"}
    )
    metrics.main(
        ["record", "--session", "keep", "--loop", "code-review", "--provider", "claude"]
    )
    metrics.main(["prune", "--older-than", "1d"])
    assert [row["session"] for row in _rows(ledger)] == ["keep"]


@pytest.mark.unit
def test_sessions_honors_an_explicit_session_filter(ledger: Path) -> None:
    for session in ("a", "b"):
        metrics.main(
            [
                "record",
                "--session",
                session,
                "--loop",
                "code-review",
                "--provider",
                "claude",
            ]
        )
    args = metrics.build_parser().parse_args(["sessions", "--session", "a"])
    kept = metrics.filter_rows(metrics.read_rows(), args)
    assert [row["session"] for row in kept] == ["a"]


@pytest.mark.unit
def test_prune_rewrites_in_place_rather_than_swapping_the_inode(ledger: Path) -> None:
    """Replacing the path would strand writers holding the old inode."""
    metrics.append_row({"kind": "invocation", "ts": "2020-01-01T00:00:00Z"})
    metrics.main(["record", "--session", "keep", "--loop", "x", "--provider", "claude"])
    before = ledger.stat().st_ino

    metrics.main(["prune", "--older-than", "1d"])

    assert ledger.stat().st_ino == before


@pytest.mark.unit
def test_prune_does_not_lose_a_row_written_by_another_process(
    ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The exact race the review flagged: append lands inside prune's window."""
    metrics.append_row(
        {"kind": "invocation", "ts": "2020-01-01T00:00:00Z", "session": "stale"}
    )
    metrics.main(["record", "--session", "keep", "--loop", "x", "--provider", "claude"])

    state_dir = os.environ["AGENT_LOOPS_STATE_DIR"]
    started: list[subprocess.Popen[bytes]] = []
    real_fsync = metrics.os.fsync

    def racing_fsync(fd: int) -> None:
        # Fires inside prune's lock, after the rewrite and before release.
        if not started:
            started.append(
                subprocess.Popen(
                    [
                        sys.executable,
                        str(METRICS_PATH),
                        "record",
                        "--session",
                        "raced",
                        "--loop",
                        "x",
                        "--provider",
                        "claude",
                    ],
                    env={**os.environ, "AGENT_LOOPS_STATE_DIR": state_dir},
                )
            )
        real_fsync(fd)

    monkeypatch.setattr(metrics.os, "fsync", racing_fsync)
    metrics.main(["prune", "--older-than", "1d"])

    assert started, "the racing writer never started"
    assert started[0].wait(timeout=30) == 0

    sessions = [row.get("session") for row in _rows(ledger)]
    assert "stale" not in sessions, "prune should have dropped the old row"
    assert "keep" in sessions
    assert "raced" in sessions, "a row written during prune was lost"


@pytest.mark.unit
def test_prune_leaves_no_backup_behind_on_success(ledger: Path) -> None:
    metrics.append_row({"kind": "invocation", "ts": "2020-01-01T00:00:00Z"})
    metrics.main(["prune", "--older-than", "1d"])
    assert not ledger.with_name(ledger.name + ".bak").exists()


# --- Task rollup and outcome reporting ----------------------------------------


def _invocation(**overrides: object) -> dict:
    row = {
        "kind": "invocation",
        "ts": "2026-09-17T10:00:00Z",
        "session": "s1",
        "loop": "code-review",
        "provider": "claude",
        "status": "ok",
        "tokens": {"total_input": 1000, "output": 200},
        "cost_usd": 0.10,
        "duration_s": 30.0,
    }
    row.update(overrides)
    return row


def _close(**overrides: object) -> dict:
    row = {
        "kind": "loop_close",
        "ts": "2026-09-17T10:05:00Z",
        "session": "s1",
        "loop": "code-review",
        "cycles": 1,
        "breaker": "clean",
        "outcome": "accepted",
        "human": "none",
    }
    row.update(overrides)
    return row


@pytest.mark.unit
def test_task_key_prefers_an_explicit_id_over_session_and_loop() -> None:
    assert metrics.task_key(
        {"task": "T-1", "session": "s1", "loop": "code-review"}
    ) == (
        "task",
        "T-1",
    )


@pytest.mark.unit
def test_task_key_prefers_run_id_over_replayed_corpus_task() -> None:
    assert metrics.task_key(
        {
            "run_id": "run-workflow-d",
            "task": "same-corpus-task",
            "session": "s1",
            "loop": "code-review",
        }
    ) == ("run", "run-workflow-d")


@pytest.mark.unit
def test_task_key_falls_back_for_rows_written_before_task_ids() -> None:
    # Schema 1 rows carry no task id; they must still roll up rather than vanish.
    assert metrics.task_key({"session": "s1", "loop": "code-review"}) == (
        "session-loop",
        "s1::code-review",
    )


@pytest.mark.unit
def test_two_tasks_in_one_session_do_not_merge_their_spend() -> None:
    rows = [
        _invocation(task="T-A", cost_usd=0.10),
        _close(task="T-A"),
        _invocation(task="T-B", cost_usd=0.90),
        _close(task="T-B", outcome="rejected"),
    ]
    tasks = {task["key"]: task for task in metrics.build_tasks(rows)}
    assert tasks["T-A"]["cost_usd"] == pytest.approx(0.10)
    assert tasks["T-B"]["cost_usd"] == pytest.approx(0.90)
    assert tasks["T-B"]["outcome"] == "rejected"


@pytest.mark.unit
def test_task_cost_includes_the_cycles_that_had_to_be_redone() -> None:
    rows = [
        _invocation(task="T-A", cycle=1, cost_usd=0.10),
        _invocation(task="T-A", cycle=2, cost_usd=0.10),
        _invocation(task="T-A", status="timeout", cost_usd=0.01),
        _close(task="T-A", cycles=2),
    ]
    (task,) = metrics.build_tasks(rows)
    assert task["invocations"] == 3
    assert task["retries"] == 1
    assert task["cost_usd"] == pytest.approx(0.21)


@pytest.mark.unit
def test_secondary_reviewer_rows_mark_the_task_dual_reviewed() -> None:
    rows = [
        _invocation(task="T-A", role="primary"),
        _invocation(task="T-A", role="secondary", provider="codex"),
        _close(task="T-A", disagreements=2),
    ]
    (task,) = metrics.build_tasks(rows)
    assert task["dual_reviewed"] is True
    assert task["disagreements"] == 2
    assert task["providers"] == ["claude", "codex"]


@pytest.mark.unit
def test_cost_per_verified_success_charges_failed_tasks_to_the_successes() -> None:
    """The headline metric: a cheap model that must be rerun is not cheap.

    One task succeeded and one was abandoned, $1.00 spent in total. The answer is
    $1.00 per verified success, not the $0.40 the successful run happened to cost.
    """
    rows = [
        _invocation(task="T-A", cost_usd=0.40),
        _close(task="T-A", outcome="accepted"),
        _invocation(task="T-B", cost_usd=0.60),
        _close(task="T-B", outcome="abandoned"),
    ]
    overall = metrics.report(rows, "task-class")["overall"]
    assert overall["accepted"] == 1
    assert overall["abandoned"] == 1
    assert overall["cost_usd"] == pytest.approx(1.00)
    assert overall["cost_per_verified"] == pytest.approx(1.00)


@pytest.mark.unit
def test_report_splits_a_cheap_model_from_its_true_cost() -> None:
    rows = [
        _invocation(task="T-A", task_class="refactor", model="opus", cost_usd=0.42),
        _close(task="T-A", task_class="refactor", outcome="accepted"),
        _invocation(task="T-B", task_class="migration", model="haiku", cost_usd=0.06),
        _close(
            task="T-B",
            task_class="migration",
            outcome="rejected",
            human="rescue",
            breaker="fired",
        ),
        _invocation(task="T-C", task_class="migration", model="haiku", cost_usd=0.06),
        _close(task="T-C", task_class="migration", outcome="accepted"),
    ]
    buckets = metrics.report(rows, "model")["buckets"]
    # Per call haiku is 7x cheaper; per verified success it is only ~2x cheaper.
    assert buckets["opus"]["cost_per_verified"] == pytest.approx(0.42)
    assert buckets["haiku"]["cost_per_verified"] == pytest.approx(0.12)
    assert buckets["haiku"]["acceptance_rate"] == pytest.approx(0.5)
    assert buckets["haiku"]["breaker_rate"] == pytest.approx(0.5)
    assert buckets["haiku"]["human_rate"] == pytest.approx(0.5)


@pytest.mark.unit
def test_report_leaves_cost_per_verified_undefined_with_no_successes() -> None:
    rows = [
        _invocation(task="T-A", cost_usd=0.5),
        _close(task="T-A", outcome="rejected"),
    ]
    overall = metrics.report(rows, "task-class")["overall"]
    assert overall["cost_per_verified"] is None
    assert overall["acceptance_rate"] == pytest.approx(0.0)


@pytest.mark.unit
def test_report_says_so_rather_than_printing_a_misleading_zero() -> None:
    rows = [
        _invocation(task="T-A", cost_usd=0.5),
        _close(task="T-A", outcome="rejected"),
    ]
    text = metrics.format_report(metrics.report(rows, "task-class"), "test")
    assert "not yet computable" in text


@pytest.mark.unit
def test_an_open_task_is_counted_but_never_read_as_a_success() -> None:
    rows = [_invocation(task="T-A", cost_usd=0.5)]
    overall = metrics.report(rows, "task-class")["overall"]
    assert overall["tasks"] == 1
    assert overall["unclosed"] == 1
    assert overall["accepted"] == 0
    assert overall["acceptance_rate"] is None


@pytest.mark.unit
def test_unclassed_tasks_get_their_own_bucket_rather_than_being_dropped() -> None:
    rows = [_invocation(task="T-A", cost_usd=0.5), _close(task="T-A")]
    buckets = metrics.report(rows, "task-class")["buckets"]
    assert buckets["(unclassed)"]["tasks"] == 1


@pytest.mark.unit
def test_report_cost_is_flagged_as_a_floor_when_a_provider_omits_cost() -> None:
    rows = [_invocation(task="T-A", cost_usd=None), _close(task="T-A")]
    overall = metrics.report(rows, "task-class")["overall"]
    assert overall["cost_known"] is False
    text = metrics.format_report(metrics.report(rows, "task-class"), "test")
    assert "floors" in text


@pytest.mark.unit
def test_record_and_close_round_trip_the_task_fields(ledger: Path) -> None:
    metrics.main(
        [
            "record",
            "--session",
            "s1",
            "--task",
            "T-9",
            "--task-class",
            "migration",
            "--loop",
            "code-review",
            "--provider",
            "claude",
        ]
    )
    metrics.main(
        [
            "close",
            "--session",
            "s1",
            "--task",
            "T-9",
            "--task-class",
            "migration",
            "--loop",
            "code-review",
            "--cycles",
            "2",
            "--outcome",
            "accepted",
            "--human",
            "guidance",
            "--disagreements",
            "3",
        ]
    )
    invocation, close = _rows(ledger)
    assert invocation["task"] == "T-9"
    assert invocation["task_class"] == "migration"
    assert close["outcome"] == "accepted"
    assert close["human"] == "guidance"
    assert close["disagreements"] == 3


@pytest.mark.unit
def test_task_fields_can_come_from_the_environment(
    ledger: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("AGENT_LOOPS_TASK", "T-env")
    monkeypatch.setenv("AGENT_LOOPS_TASK_CLASS", "bugfix")
    metrics.main(
        ["record", "--session", "s1", "--loop", "code-review", "--provider", "claude"]
    )
    (row,) = _rows(ledger)
    assert row["task"] == "T-env"
    assert row["task_class"] == "bugfix"


@pytest.mark.unit
def test_close_rejects_an_outcome_outside_the_vocabulary(ledger: Path) -> None:
    with pytest.raises(SystemExit):
        metrics.main(
            [
                "close",
                "--session",
                "s1",
                "--loop",
                "code-review",
                "--cycles",
                "1",
                "--outcome",
                "probably-fine",
            ]
        )


# --- Cross-model agreement ----------------------------------------------------


AGREEMENT_ARTIFACT = """## Code Review: dual reviewer synthesis

**Iteration:** 1 of 3

### Findings
_No findings._

### Summary
- P0: 2 findings (MUST fix)
- P1: 1 findings (MUST fix)
- P2: 0 findings (file issues)
- P3: 0 findings (file issues)
- **Verdict:** BLOCKED

### Reviewer Agreement

- Agreed findings: 1
- Raised only by claude: 2 (P1-001, P2-001)
- Raised only by codex: 1 (P0-001)
- Severity conflicts: 1
"""


@pytest.mark.unit
def test_parse_artifact_reads_the_agreement_block(tmp_path: Path) -> None:
    path = tmp_path / "synth.md"
    path.write_text(AGREEMENT_ARTIFACT, encoding="utf-8")
    parsed = metrics.parse_artifact(path)
    assert parsed["agreed_findings"] == 1
    assert parsed["solo_findings"] == 3
    assert parsed["severity_conflicts"] == 1
    # The agreement block must not disturb the severity counts beside it.
    assert parsed["findings"] == {"P0": 2, "P1": 1, "P2": 0, "P3": 0}


@pytest.mark.unit
def test_a_single_reviewer_artifact_carries_no_agreement_fields(
    tmp_path: Path,
) -> None:
    path = tmp_path / "solo.md"
    path.write_text(
        AGREEMENT_ARTIFACT.split("### Reviewer Agreement")[0], encoding="utf-8"
    )
    parsed = metrics.parse_artifact(path)
    assert "agreed_findings" not in parsed
    assert "solo_findings" not in parsed


@pytest.mark.unit
def test_agreement_counts_mark_the_task_dual_reviewed() -> None:
    rows = [
        _invocation(task="T-A", agreed_findings=1, solo_findings=3),
        _close(task="T-A"),
    ]
    (task,) = metrics.build_tasks(rows)
    assert task["dual_reviewed"] is True
    assert task["agreed_findings"] == 1
    assert task["solo_findings"] == 3


@pytest.mark.unit
def test_agreement_is_taken_at_its_maximum_not_summed_across_rows() -> None:
    """Primary and secondary rows can both carry the same synthesis figures."""
    rows = [
        _invocation(task="T-A", role="primary", agreed_findings=2, solo_findings=3),
        _invocation(task="T-A", role="secondary", agreed_findings=2, solo_findings=3),
        _close(task="T-A"),
    ]
    (task,) = metrics.build_tasks(rows)
    assert task["agreed_findings"] == 2
    assert task["solo_findings"] == 3


@pytest.mark.unit
def test_report_shows_how_much_divergence_survived_triage() -> None:
    rows = [
        _invocation(task="T-A", agreed_findings=1, solo_findings=4),
        _close(task="T-A", disagreements=1),
    ]
    overall = metrics.report(rows, "task-class")["overall"]
    # Four of five findings were raised by only one reviewer ...
    assert overall["solo_rate"] == pytest.approx(0.8)
    # ... but only one of those four turned out to be real.
    assert overall["confirmed_solo_rate"] == pytest.approx(0.25)


@pytest.mark.unit
def test_cross_model_rates_are_undefined_without_a_second_reviewer() -> None:
    rows = [_invocation(task="T-A"), _close(task="T-A")]
    overall = metrics.report(rows, "task-class")["overall"]
    assert overall["solo_rate"] is None
    assert overall["confirmed_solo_rate"] is None


@pytest.mark.unit
def test_report_omits_the_cross_model_block_when_nothing_was_dual_reviewed() -> None:
    rows = [_invocation(task="T-A"), _close(task="T-A")]
    text = metrics.format_report(metrics.report(rows, "task-class"), "test")
    assert "Cross-model review" not in text


@pytest.mark.unit
def test_report_shows_the_cross_model_block_when_a_second_reviewer_ran() -> None:
    rows = [
        _invocation(task="T-A", agreed_findings=1, solo_findings=2),
        _close(task="T-A", disagreements=1),
    ]
    text = metrics.format_report(metrics.report(rows, "task-class"), "test")
    assert "Cross-model review" in text
