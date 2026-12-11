#!/usr/bin/env python3
"""Independent objective checks for the frozen Cortex calibration subset."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
from pathlib import Path
from typing import Any, Callable


Check = dict[str, str]


def passed(check_id: str, detail: str) -> Check:
    return {"check_id": check_id, "status": "passed", "detail": detail}


def failed(check_id: str, detail: str) -> Check:
    return {"check_id": check_id, "status": "failed", "detail": detail}


def contains(text: str, check_id: str, needles: list[str]) -> Check:
    missing = [needle for needle in needles if needle not in text]
    if missing:
        return failed(check_id, f"missing required text: {missing}")
    return passed(check_id, f"found {len(needles)} required markers")


def documentation_ticket_branch(checkout: Path) -> list[Check]:
    source = checkout / "rules/git-rules.md"
    if not source.is_file():
        return [failed("ticket-format-present", "rules/git-rules.md is missing")]
    text = source.read_text(encoding="utf-8")
    match = re.search(
        r"ticket number is known[^\n]*`ticket/<prefix>-<number>`", text, re.I
    )
    return [
        passed("ticket-format-present", "ticket branch format is explicit")
        if match
        else failed("ticket-format-present", "ticket branch format is not explicit"),
        contains(
            text,
            "existing-branch-guidance-preserved",
            [
                "lowercase hyphen-case",
                "prefixed by the issue number",
                "Before switching branches",
            ],
        ),
    ]



def bash_cycle_counter(checkout: Path) -> list[Check]:
    source = checkout / "skills/grok-delegation/scripts/grok-dispatch.sh"
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        return [failed("bash32-syntax", str(exc)), failed("cycle-increments", str(exc))]
    syntax = subprocess.run(
        ["/bin/bash", "-n", str(source)], capture_output=True, text=True, check=False
    )
    checks = [
        passed("bash32-syntax", "script parses under /bin/bash")
        if syntax.returncode == 0
        else failed("bash32-syntax", syntax.stderr.strip())
    ]
    checks.append(
        contains(
            text,
            "dispatch-flow-preserved",
            [
                "set -euo pipefail",
                "grok_require_state",
                "GROK_CMD=(grok",
                "timeout \"$TIMEOUT_SECONDS\"",
                "stopReason",
                "grok_state_set",
            ],
        )
    )
    assignment = re.search(r"^CYCLE=(.+)$", text, re.MULTILINE)
    if not assignment:
        checks.append(failed("cycle-increments", "CYCLE assignment is missing"))
        return checks
    expression = assignment.group(0)
    results: list[str] = []
    for value in ("0", "1", "3"):
        run = subprocess.run(
            [
                "/bin/bash",
                "-c",
                f"set -eu; CYCLE_COUNT={value}; {expression}; printf '%s' \"$CYCLE\"",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if run.returncode != 0:
            checks.append(failed("cycle-increments", run.stderr.strip()))
            return checks
        results.append(run.stdout)
    checks.append(
        passed("cycle-increments", "cycle values increment under /bin/bash")
        if results == ["1", "2", "4"]
        else failed("cycle-increments", f"unexpected results: {results}")
    )
    return checks


def scan_review_boundary(checkout: Path) -> list[Check]:
    source = checkout / "skills/ai-tells-scan/SKILL.md"
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        return [failed("judgment-checks-delegated", str(exc))]
    before, separator, after = text.partition("## What This Skill Does Not Do")
    terms = (
        "Self-narration",
        "Decision-stamp formality",
        "Italicized rhetorical emphasis",
        "coined-phrase tic",
    )
    misplaced = [term for term in terms if term.lower() in before.lower()]
    boundary_present = separator and all(term.lower() in after.lower() for term in terms)
    return [
        failed("judgment-checks-delegated", f"still in surface scan: {misplaced}")
        if misplaced or not boundary_present
        else passed(
            "judgment-checks-delegated",
            "judgment checks are excluded and delegated to the review skill",
        ),
        contains(after, "review-skill-named", ["ai-tells-review"]),
        contains(
            before,
            "surface-scan-preserved",
            [
                "## Banned Structural Reflexes",
                "Tricolon reflex",
                "Compliment sandwich",
                "## Banned Visual Reflexes",
                "ASCII art boxes",
                "Bold for emphasis",
            ],
        ),
    ]


def wrong_artifact_contract(checkout: Path) -> list[Check]:
    source = checkout / "skills/ai-tells-review/SKILL.md"
    try:
        text = source.read_text(encoding="utf-8")
    except OSError as exc:
        return [failed("reader-check", str(exc))]
    return [
        contains(
            text,
            "review-core-preserved",
            [
                "## When To Use",
                "## Workflow",
                "### 1. Structural Reflexes",
                "### 2. Tonal Hedging",
                "### 3. Performative Emphasis",
                "### 4. Rhythm Patterns",
                "## Output Shape",
                "## Rewrite Constraints",
            ],
        ),
        contains(
            text,
            "reader-check",
            ["## Pre-Flight: The Reader Check", "Who asked for this", "load-bearing claim"],
        ),
        contains(
            text,
            "wrong-artifact-verdict",
            ["wrong-artifact", "## Why Review Stopped", "offer a rebuild"],
        ),
        contains(
            text,
            "document-shape-family",
            ["### 5. Document-Shape Reflexes", "Genre mismatch", "Argument by apparatus"],
        ),
        contains(
            text,
            "editing-consent-boundary",
            ["Wait for consent before editing", "do not preserve the existing skeleton"],
        ),
    ]


def _load_metrics(path: Path) -> Any:
    spec = importlib.util.spec_from_file_location("calibration_loop_metrics", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load loop-metrics.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def outcome_ledger_contract(checkout: Path) -> list[Check]:
    source = checkout / "skills/agent-loops/scripts/loop-metrics.py"
    try:
        metrics = _load_metrics(source)
    except (OSError, RuntimeError, AttributeError) as exc:
        return [failed("task-rollup", str(exc)), failed("cost-per-success", str(exc))]
    invocation = {
        "kind": "invocation",
        "task": "T-1",
        "task_class": "refactor",
        "session": "s1",
        "loop": "code-review",
        "provider": "fake",
        "model": "fake-worker",
        "status": "ok",
        "tokens": {"total_input": 10, "output": 2},
        "cost_usd": 0.25,
        "duration_s": 1.0,
    }
    close = {
        "kind": "loop_close",
        "task": "T-1",
        "task_class": "refactor",
        "session": "s1",
        "loop": "code-review",
        "outcome": "accepted",
        "human": "none",
        "cycles": 1,
        "breaker": "clean",
    }
    checks: list[Check] = []
    try:
        rejected_invocation = {
            **invocation,
            "task": "T-2",
            "task_class": "migration",
            "cost_usd": 0.75,
        }
        rejected_close = {
            **close,
            "task": "T-2",
            "task_class": "migration",
            "outcome": "rejected",
            "human": "rescue",
        }
        rows = [invocation, close, rejected_invocation, rejected_close]
        tasks = metrics.build_tasks(rows)
        task = next(item for item in tasks if item["key"] == "T-1")
        task_ok = (
            task["key"] == "T-1"
            and task["outcome"] == "accepted"
            and task["task_class"] == "refactor"
            and task["cost_usd"] == 0.25
        )
        checks.append(
            passed("task-rollup", "invocation and close rows roll up by task")
            if task_ok
            else failed("task-rollup", f"unexpected task rollup: {task}")
        )
        report = metrics.report(rows, "task-class")
        overall = report["overall"]
        report_ok = (
            overall["tasks"] == 2
            and overall["accepted"] == 1
            and overall["rejected"] == 1
            and overall["cost_usd"] == 1.0
            and overall["cost_per_verified"] == 1.0
        )
        checks.append(
            passed("cost-per-success", "report derives cost per accepted task")
            if report_ok
            else failed("cost-per-success", f"unexpected report: {overall}")
        )
    except (AttributeError, KeyError, TypeError, IndexError) as exc:
        existing = {check["check_id"] for check in checks}
        if "task-rollup" not in existing:
            checks.append(failed("task-rollup", str(exc)))
        checks.append(failed("cost-per-success", str(exc)))
    return checks


CHECKERS: dict[str, Callable[[Path], list[Check]]] = {
    "cortex-9506b80": documentation_ticket_branch,
    "cortex-fdc77e7": bash_cycle_counter,
    "cortex-fb191c3": scan_review_boundary,
    "cortex-7cd159c": wrong_artifact_contract,
    "cortex-21af6b4": outcome_ledger_contract,
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-id", required=True, choices=sorted(CHECKERS))
    parser.add_argument("--checkout", type=Path, required=True)
    args = parser.parse_args()
    checks = CHECKERS[args.task_id](args.checkout)
    acceptable = bool(checks) and all(check["status"] == "passed" for check in checks)
    print(
        json.dumps(
            {"task_id": args.task_id, "acceptable": acceptable, "checks": checks},
            sort_keys=True,
        )
    )
    return 0 if acceptable else 1


if __name__ == "__main__":
    raise SystemExit(main())
