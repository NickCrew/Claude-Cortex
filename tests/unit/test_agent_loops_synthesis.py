"""Unit tests for dual-reviewer synthesis and its finding-level comparison."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNTH_PATH = REPO_ROOT / "skills/agent-loops/scripts/synthesize-review-artifacts.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("synthesize_review", SYNTH_PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["synthesize_review"] = module
    spec.loader.exec_module(module)
    return module


synth = _load()


def _artifact(findings: str, summary: str = "") -> str:
    return f"""## Code Review: a change

**Files reviewed:** src/client.py
**Iteration:** 1 of 3

### Findings

{findings}

### Summary
{summary or "- P0: 0 findings (MUST fix)"}
- **Verdict:** BLOCKED
"""


def _finding(
    ident: str = "P0-001",
    title: str = "Unbounded retry loop can hang the caller",
    path: str = "src/client.py:42-55",
    issue: str = "The retry loop has no maximum attempt count.",
) -> str:
    return f"""#### {ident}: {title}
**File:** `{path}`
**Perspective:** Correctness
**Issue:** {issue}
**Impact:** The calling thread never returns.
"""


# --- Parsing ------------------------------------------------------------------


@pytest.mark.unit
def test_parse_reads_severity_id_title_and_location() -> None:
    (finding,) = synth.parse_findings(_artifact(_finding()), "claude")
    assert finding.severity == "P0"
    assert finding.ident == "P0-001"
    assert finding.title == "Unbounded retry loop can hang the caller"
    assert finding.path == "src/client.py"
    assert finding.start == 42
    assert finding.end == 55
    assert finding.reviewer == "claude"


@pytest.mark.unit
def test_parse_handles_a_single_line_citation() -> None:
    (finding,) = synth.parse_findings(_artifact(_finding(path="src/client.py:70")))
    assert (finding.start, finding.end) == (70, 70)


@pytest.mark.unit
def test_parse_tolerates_a_location_with_no_line_number() -> None:
    (finding,) = synth.parse_findings(_artifact(_finding(path="src/client.py")))
    assert finding.path == "src/client.py"
    assert finding.start is None


@pytest.mark.unit
def test_parse_returns_nothing_for_a_review_with_no_findings() -> None:
    assert synth.parse_findings(_artifact("_No findings._")) == []


@pytest.mark.unit
def test_parse_separates_adjacent_finding_blocks() -> None:
    findings = synth.parse_findings(
        _artifact(_finding("P0-001") + "\n" + _finding("P1-001", title="Other issue"))
    )
    assert [f.ident for f in findings] == ["P0-001", "P1-001"]


# --- Matching -----------------------------------------------------------------


@pytest.mark.unit
def test_the_same_defect_described_differently_is_one_finding() -> None:
    """The case that matters: two models, same bug, different words and lines."""
    primary = synth.parse_findings(_artifact(_finding()), "claude")
    secondary = synth.parse_findings(
        _artifact(
            _finding(
                ident="P1-001",
                title="Retry loop lacks a maximum attempt count and can hang callers",
                path="src/client.py:44",
                issue="There is no bound on retries, so the caller hangs.",
            )
        ),
        "codex",
    )
    agreement = synth.compare_findings(primary, secondary)
    assert len(agreement.agreed) == 1
    assert agreement.solo == 0
    assert agreement.severity_conflicts == 1


@pytest.mark.unit
def test_two_unrelated_findings_in_the_same_file_stay_separate() -> None:
    primary = synth.parse_findings(_artifact(_finding()), "claude")
    secondary = synth.parse_findings(
        _artifact(
            _finding(
                ident="P0-001",
                title="Credentials written to the debug log",
                path="src/client.py:91",
                issue="The auth header is logged verbatim at debug level.",
            )
        ),
        "codex",
    )
    agreement = synth.compare_findings(primary, secondary)
    assert agreement.agreed == []
    assert len(agreement.primary_only) == 1
    assert len(agreement.secondary_only) == 1


@pytest.mark.unit
def test_an_identical_finding_in_a_different_file_is_not_merged() -> None:
    primary = synth.parse_findings(_artifact(_finding(path="src/client.py:42")))
    secondary = synth.parse_findings(_artifact(_finding(path="src/server.py:42")))
    assert synth.compare_findings(primary, secondary).agreed == []


@pytest.mark.unit
def test_paths_at_different_depths_still_match() -> None:
    primary = synth.parse_findings(_artifact(_finding(path="repo/src/client.py:42")))
    secondary = synth.parse_findings(_artifact(_finding(path="src/client.py:42")))
    assert len(synth.compare_findings(primary, secondary).agreed) == 1


@pytest.mark.unit
def test_each_finding_is_paired_at_most_once() -> None:
    primary = synth.parse_findings(
        _artifact(_finding("P0-001") + "\n" + _finding("P0-002"))
    )
    secondary = synth.parse_findings(_artifact(_finding("P0-001")))
    agreement = synth.compare_findings(primary, secondary)
    assert len(agreement.agreed) == 1
    assert len(agreement.primary_only) == 1
    assert agreement.secondary_only == []


@pytest.mark.unit
def test_a_review_with_no_findings_makes_everything_solo() -> None:
    primary = synth.parse_findings(_artifact(_finding()), "claude")
    agreement = synth.compare_findings(primary, [])
    assert len(agreement.primary_only) == 1
    assert agreement.solo == 1


# --- Counting -----------------------------------------------------------------


@pytest.mark.unit
def test_a_defect_both_reviewers_raised_is_counted_once() -> None:
    """Summing both summaries would report two P0s where one defect exists."""
    primary = synth.parse_findings(_artifact(_finding()))
    secondary = synth.parse_findings(_artifact(_finding()))
    counts = synth.unique_counts(synth.compare_findings(primary, secondary))
    assert counts["P0"] == 1


@pytest.mark.unit
def test_an_agreed_pair_is_counted_at_the_higher_severity() -> None:
    primary = synth.parse_findings(_artifact(_finding("P0-001")))
    secondary = synth.parse_findings(_artifact(_finding("P2-001")))
    counts = synth.unique_counts(synth.compare_findings(primary, secondary))
    assert counts["P0"] == 1
    assert counts["P2"] == 0


@pytest.mark.unit
def test_solo_findings_keep_their_own_severity() -> None:
    primary = synth.parse_findings(_artifact(_finding("P1-001")))
    secondary = synth.parse_findings(
        _artifact(
            _finding(
                "P3-001",
                title="Prefer a named constant",
                path="src/other.py:9",
                issue="Style only.",
            )
        )
    )
    counts = synth.unique_counts(synth.compare_findings(primary, secondary))
    assert counts["P1"] == 1
    assert counts["P3"] == 1


# --- Rendering ----------------------------------------------------------------


@pytest.mark.unit
def test_the_agreement_section_reports_both_sides_and_its_own_limits() -> None:
    primary = synth.parse_findings(_artifact(_finding()), "claude")
    secondary = synth.parse_findings(
        _artifact(_finding("P2-001", title="Unrelated", path="src/other.py:3")), "codex"
    )
    text = synth.format_agreement(
        synth.compare_findings(primary, secondary), "claude", "codex"
    )
    assert "Raised only by claude: 1" in text
    assert "Raised only by codex: 1" in text
    # The number must not be read as fact without triage.
    assert "heuristic" in text


@pytest.mark.unit
def test_agreement_line_format_is_what_the_ledger_parses() -> None:
    """The ledger reads these lines back; the two formats must not drift apart."""
    metrics_path = REPO_ROOT / "skills/agent-loops/scripts/loop-metrics.py"
    spec = importlib.util.spec_from_file_location("loop_metrics_x", metrics_path)
    assert spec and spec.loader
    metrics = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(metrics)

    primary = synth.parse_findings(_artifact(_finding()), "claude")
    secondary = synth.parse_findings(
        _artifact(_finding("P2-001", title="Unrelated", path="src/other.py:3")), "codex"
    )
    text = synth.format_agreement(
        synth.compare_findings(primary, secondary), "claude", "codex"
    )
    assert metrics._AGREED_RE.search(text).group(1) == "0"
    assert sum(int(n) for n in metrics._SOLO_RE.findall(text)) == 2
    assert metrics._CONFLICT_RE.search(text).group(1) == "0"


@pytest.mark.unit
def test_the_agreement_section_never_looks_like_a_summary_count() -> None:
    """`- P0: N findings` anywhere else would corrupt the ledger's severity counts."""
    metrics_path = REPO_ROOT / "skills/agent-loops/scripts/loop-metrics.py"
    spec = importlib.util.spec_from_file_location("loop_metrics_y", metrics_path)
    assert spec and spec.loader
    metrics = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(metrics)

    primary = synth.parse_findings(_artifact(_finding()), "claude")
    text = synth.format_agreement(
        synth.compare_findings(primary, []), "claude", "codex"
    )
    assert metrics._SUMMARY_RE.findall(text) == []
