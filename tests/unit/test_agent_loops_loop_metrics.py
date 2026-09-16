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
    assert row["deferred"] == {"P2": 3, "P3": 5}


@pytest.mark.unit
def test_close_without_breaker_is_marked_clean(ledger: Path) -> None:
    metrics.main(["close", "--session", "s1", "--loop", "test-audit", "--cycles", "1"])
    assert _rows(ledger)[0]["breaker"] == "clean"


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
