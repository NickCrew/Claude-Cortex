#!/usr/bin/env python3
"""Synthesize two agent-loops review artifacts into one contract artifact.

Beyond stitching the two reviews together, this compares them finding by finding
so the ledger can answer whether a second model is earning its cost. A finding
both reviewers raised is agreement; one only a single reviewer raised is where
cross-model review either caught something or wasted money.

The comparison is a heuristic over free text, not a semantic judgement. Two
reviewers describe the same defect in different words and often cite lines a few
apart, so matching is by file, then line proximity and title similarity. It is
tuned to under-merge: when in doubt it reports two findings rather than one, so
`agreed` is a floor and the solo counts are a ceiling.
"""

from __future__ import annotations

import argparse
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path


def read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def section(text: str, start: str, end: str) -> str:
    match = re.search(
        rf"^{re.escape(start)}\s*\n(?P<body>.*?)(?=^{re.escape(end)}\s*$)",
        text,
        flags=re.MULTILINE | re.DOTALL,
    )
    if not match:
        return "_No section content found._"
    body = match.group("body").strip()
    return body or "_No findings._"


def first_line(text: str, label: str, fallback: str) -> str:
    match = re.search(
        rf"^{re.escape(label)}\s*(?P<value>.+)$", text, flags=re.MULTILINE
    )
    return match.group("value").strip() if match else fallback


def code_count(text: str, severity: str) -> int:
    match = re.search(
        rf"^- {severity}: (?P<count>\d+) findings", text, flags=re.MULTILINE
    )
    return int(match.group("count")) if match else 0


def audit_count(text: str, label: str) -> int:
    match = re.search(
        rf"^- {re.escape(label)}: (?P<count>\d+)\s*$", text, flags=re.MULTILINE
    )
    return int(match.group("count")) if match else 0


def behavior_rows(text: str, provider: str) -> list[str]:
    body = section(text, "### Behavior Inventory", "### Prioritized Gaps")
    rows: list[str] = []
    for line in body.splitlines():
        stripped = line.strip()
        content = stripped.strip("|").strip()
        if not stripped.startswith("|") or not content:
            continue
        if re.match(r"(?i)^behavior\s*\|\s*coverage", content):
            continue
        if re.fullmatch(r"\|[\s\-:|]+", stripped):
            continue
        row_content = stripped[:-1].rstrip() if stripped.endswith("|") else stripped
        rows.append(f"{row_content} ({provider}) |")
    return rows


# --- Finding-level comparison -------------------------------------------------

_FINDING_RE = re.compile(r"^#### (P[0-3])-(\d+):\s*(?P<title>.+?)\s*$", re.MULTILINE)
_FILE_RE = re.compile(r"^\*\*File:\*\*\s*`?(?P<path>[^`\n]+?)`?\s*$", re.MULTILINE)
_BODY_RE = re.compile(
    r"^\*\*(?:Issue|Impact|Recommendation)::?\*\*\s*(?P<text>.+?)\s*$", re.MULTILINE
)

# Two reviewers rarely cite the identical line for the same defect.
LINE_TOLERANCE = 5
# Titles alone are enough when they say nearly the same thing.
STRONG_TITLE = 0.55
# Near the same lines, a weaker title agreement still counts.
WEAK_TITLE = 0.30


@dataclass
class Finding:
    severity: str
    ident: str
    title: str
    path: str = ""
    start: int | None = None
    end: int | None = None
    body: str = ""
    reviewer: str = ""

    @property
    def text(self) -> str:
        return f"{self.title} {self.body}".strip()


def _split_location(raw: str) -> tuple[str, int | None, int | None]:
    """Pull `path/to/file.py:10-20` apart into path and line bounds."""
    raw = raw.strip().strip("`").strip()
    match = re.match(r"^(?P<path>.+?):(?P<start>\d+)(?:\s*-\s*(?P<end>\d+))?$", raw)
    if not match:
        return raw, None, None
    start = int(match.group("start"))
    end = int(match.group("end")) if match.group("end") else start
    return match.group("path").strip(), start, end


def parse_findings(text: str, reviewer: str = "") -> list[Finding]:
    """Read every `#### P<n>-<id>` block out of a review artifact."""
    body = section(text, "### Findings", "### Summary")
    matches = list(_FINDING_RE.finditer(body))
    findings: list[Finding] = []
    for index, match in enumerate(matches):
        chunk = body[
            match.end() : (
                matches[index + 1].start() if index + 1 < len(matches) else len(body)
            )
        ]
        finding = Finding(
            severity=match.group(1),
            ident=f"{match.group(1)}-{match.group(2)}",
            title=match.group("title"),
            reviewer=reviewer,
        )
        location = _FILE_RE.search(chunk)
        if location:
            finding.path, finding.start, finding.end = _split_location(
                location.group("path")
            )
        finding.body = " ".join(part.strip() for part in _BODY_RE.findall(chunk))
        findings.append(finding)
    return findings


def _same_file(left: Finding, right: Finding) -> bool:
    a, b = left.path.strip("/"), right.path.strip("/")
    if not a or not b:
        return False
    if a == b:
        return True
    # One reviewer may cite a repo-relative path and the other a fuller one.
    return a.endswith("/" + b) or b.endswith("/" + a)


def _lines_close(left: Finding, right: Finding) -> bool:
    if None in (left.start, left.end, right.start, right.end):
        return False
    assert left.start is not None and left.end is not None
    assert right.start is not None and right.end is not None
    return (
        left.start - LINE_TOLERANCE <= right.end
        and right.start - LINE_TOLERANCE <= left.end
    )


def _similarity(left: Finding, right: Finding) -> float:
    def normalize(value: str) -> str:
        return re.sub(r"[^a-z0-9 ]+", " ", value.lower())

    return SequenceMatcher(None, normalize(left.text), normalize(right.text)).ratio()


def _pair_score(left: Finding, right: Finding) -> float | None:
    """Score a candidate pair, or None when they are not the same finding."""
    if not _same_file(left, right):
        return None
    similarity = _similarity(left, right)
    if similarity >= STRONG_TITLE:
        return similarity
    if _lines_close(left, right) and similarity >= WEAK_TITLE:
        return similarity
    return None


@dataclass
class Agreement:
    agreed: list[tuple[Finding, Finding]] = field(default_factory=list)
    primary_only: list[Finding] = field(default_factory=list)
    secondary_only: list[Finding] = field(default_factory=list)

    @property
    def severity_conflicts(self) -> int:
        return sum(1 for a, b in self.agreed if a.severity != b.severity)

    @property
    def solo(self) -> int:
        return len(self.primary_only) + len(self.secondary_only)


def compare_findings(primary: list[Finding], secondary: list[Finding]) -> Agreement:
    """Pair findings greedily, best match first, each used at most once."""
    candidates = []
    for left in primary:
        for right in secondary:
            score = _pair_score(left, right)
            if score is not None:
                candidates.append((score, left, right))
    candidates.sort(key=lambda item: item[0], reverse=True)

    used_primary: set[int] = set()
    used_secondary: set[int] = set()
    result = Agreement()
    for _score, left, right in candidates:
        if id(left) in used_primary or id(right) in used_secondary:
            continue
        used_primary.add(id(left))
        used_secondary.add(id(right))
        result.agreed.append((left, right))

    result.primary_only = [f for f in primary if id(f) not in used_primary]
    result.secondary_only = [f for f in secondary if id(f) not in used_secondary]
    return result


def unique_counts(agreement: Agreement) -> dict[str, int]:
    """Severity counts over unique findings, not the sum of two reviewers.

    Adding both reviewers' summaries double-counts every defect they both found,
    which would report two P0s where one exists. An agreed pair is counted once,
    at the higher severity the two reviewers assigned.
    """
    order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3}
    counts = {severity: 0 for severity in order}
    for left, right in agreement.agreed:
        counts[min(left.severity, right.severity, key=lambda s: order[s])] += 1
    for finding in agreement.primary_only + agreement.secondary_only:
        counts[finding.severity] += 1
    return counts


def format_agreement(
    agreement: Agreement, primary_provider: str, secondary_provider: str
) -> str:
    def names(findings: list[Finding]) -> str:
        return ", ".join(f.ident for f in findings) if findings else "none"

    return f"""### Reviewer Agreement

- Agreed findings: {len(agreement.agreed)}
- Raised only by {primary_provider}: {len(agreement.primary_only)} ({names(agreement.primary_only)})
- Raised only by {secondary_provider}: {len(agreement.secondary_only)} ({names(agreement.secondary_only)})
- Severity conflicts: {agreement.severity_conflicts}

Matching is heuristic and tuned to under-merge, so agreed is a floor and the
solo counts are a ceiling. Confirm a solo finding is real before treating it as
evidence that the second reviewer earned its cost."""


def code_verdict(text: str) -> str:
    match = re.search(
        r"^- \*\*Verdict:\*\* (?P<verdict>BLOCKED|PASS WITH ISSUES|CLEAN)\s*$",
        text,
        flags=re.MULTILINE,
    )
    return match.group("verdict") if match else "PASS WITH ISSUES"


def synthesize_code_review(args: argparse.Namespace) -> str:
    primary = read_text(args.primary)
    secondary = read_text(args.secondary)

    agreement = compare_findings(
        parse_findings(primary, args.primary_provider),
        parse_findings(secondary, args.secondary_provider),
    )
    counts = unique_counts(agreement)
    # A reviewer whose findings could not be parsed must not silently report
    # zero, so fall back to the summed summaries when parsing found nothing.
    if not any(counts.values()):
        counts = {
            severity: code_count(primary, severity) + code_count(secondary, severity)
            for severity in ("P0", "P1", "P2", "P3")
        }

    verdicts = {code_verdict(primary), code_verdict(secondary)}
    if counts["P0"] or counts["P1"] or "BLOCKED" in verdicts:
        verdict = "BLOCKED"
    elif counts["P2"] or counts["P3"] or "PASS WITH ISSUES" in verdicts:
        verdict = "PASS WITH ISSUES"
    else:
        verdict = "CLEAN"

    files = first_line(primary, "**Files reviewed:**", args.files_reviewed)
    iteration = first_line(primary, "**Iteration:**", "1 of 3")
    primary_findings = section(primary, "### Findings", "### Summary")
    secondary_findings = section(secondary, "### Findings", "### Summary")

    return f"""## Code Review: dual reviewer synthesis

**Files reviewed:** {files}
**Iteration:** {iteration}
**Review mode:** primary={args.primary_provider}, secondary={args.secondary_provider}
**Primary artifact:** `{args.primary}`
**Secondary artifact:** `{args.secondary}`

### Findings

#### Primary Review ({args.primary_provider})
{primary_findings}

#### Secondary Review ({args.secondary_provider})
{secondary_findings}

### Summary
- P0: {counts["P0"]} findings (MUST fix)
- P1: {counts["P1"]} findings (MUST fix)
- P2: {counts["P2"]} findings (file issues)
- P3: {counts["P3"]} findings (file issues)
- **Verdict:** {verdict}

Counts are unique findings: a defect both reviewers raised is counted once.

{format_agreement(agreement, args.primary_provider, args.secondary_provider)}
"""


def synthesize_test_audit(args: argparse.Namespace) -> str:
    primary = read_text(args.primary)
    secondary = read_text(args.secondary)
    counts = {
        label: audit_count(primary, label) + audit_count(secondary, label)
        for label in ("Covered", "Shallow", "Missing", "P0", "P1", "P2")
    }
    rows = behavior_rows(primary, args.primary_provider) + behavior_rows(
        secondary, args.secondary_provider
    )
    if not rows:
        rows = [
            f"| Primary audit artifact | Covered | `{args.primary}` ({args.primary_provider}) |",
            f"| Secondary audit artifact | Covered | `{args.secondary}` ({args.secondary_provider}) |",
        ]
    behavior_table = "\n".join(rows)
    module = first_line(primary, "**Module:**", args.module or "(see primary artifact)")
    tests = first_line(primary, "**Tests:**", args.tests or "(see primary artifact)")
    mode = first_line(primary, "**Mode:**", args.audit_mode or "full")
    primary_gaps = section(primary, "### Prioritized Gaps", "### Summary")
    secondary_gaps = section(secondary, "### Prioritized Gaps", "### Summary")

    return f"""## Test Gap Report: dual reviewer synthesis

**Module:** {module}
**Tests:** {tests}
**Mode:** {mode}
**Review mode:** primary={args.primary_provider}, secondary={args.secondary_provider}
**Primary artifact:** `{args.primary}`
**Secondary artifact:** `{args.secondary}`

### Behavior Inventory

| Behavior | Coverage | Evidence |
|----------|----------|----------|
{behavior_table}

### Prioritized Gaps

#### Primary Audit ({args.primary_provider})
{primary_gaps}

#### Secondary Audit ({args.secondary_provider})
{secondary_gaps}

### Summary
- Covered: {counts["Covered"]}
- Shallow: {counts["Shallow"]}
- Missing: {counts["Missing"]}
- P0: {counts["P0"]}
- P1: {counts["P1"]}
- P2: {counts["P2"]}
"""


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("code-review", "test-audit"))
    parser.add_argument("--primary", type=Path, required=True)
    parser.add_argument("--secondary", type=Path, required=True)
    parser.add_argument("--primary-provider", required=True)
    parser.add_argument("--secondary-provider", required=True)
    parser.add_argument("--files-reviewed", default="(see primary artifact)")
    parser.add_argument("--module", default="(see primary artifact)")
    parser.add_argument("--tests", default="(see primary artifact)")
    parser.add_argument("--audit-mode", default="full")
    args = parser.parse_args()

    if args.mode == "code-review":
        print(synthesize_code_review(args), end="")
    else:
        print(synthesize_test_audit(args), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
