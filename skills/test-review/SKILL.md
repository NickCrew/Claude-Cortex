---
name: test-review
description: Review test quality and audit coverage gaps for a module or repository. Use for test health, missing-test analysis, coverage interpretation, and prioritized remediation planning.
---

# Test Review

Produce an evidence-backed test gap report from the code's contracts, existing tests, and fresh test results. Use Codex-only analysis. Do not require a particular delegation mechanism or outside model.

## Default outcome

Return a prioritized audit, not test implementations. If the user asks to audit and fix, use the audit to select changes, implement them, and rerun the relevant gates.

## Review contract

1. Establish the exact repository, branch, dirty state, language stack, test commands, and CI commands.
2. Read repository guidance and testing documentation before judging coverage.
3. Inventory production behaviors first. Include public contracts, validation boundaries, failures, state transitions, persistence, authorization, concurrency, and external process seams.
4. Map each behavior to tests with meaningful assertions. Classify it as covered, shallow, missing, or excluded with a stated reason.
5. Run the smallest authoritative test commands that establish current health. Distinguish collected tests, passed tests, skipped tests, and coverage-tool output.
6. Inspect CI discovery separately from local discovery. A test file that exists but is not selected by CI is a gap.
7. Probe critical tests with a bounded mutation or equivalent negative control when practical. A test that stays green after its protected behavior is broken is shallow.
8. Prioritize findings by consequence and likelihood, then state the exact test that would close each finding.

## Test quality standards

A strong test:

- asserts externally meaningful behavior or a documented internal invariant;
- fails for the defect it claims to prevent;
- covers success and the relevant failure or recovery path;
- controls time, randomness, environment, filesystem, and network dependencies;
- avoids asserting mock choreography unless the choreography is the contract;
- does not add production-only hooks for test convenience;
- uses a name that states the condition and expected result;
- leaves temporary state outside the source tree and cleans it reliably;
- stays deterministic under isolated and full-suite execution.

Flag these recurring weaknesses:

- happy-path-only coverage;
- assertions that only prove no exception occurred;
- tests that reproduce implementation logic instead of checking outcomes;
- mocks that return the value later asserted without exercising production behavior;
- broad snapshots with no focused contract assertion;
- skipped or environment-gated tests counted as active coverage;
- helper and fixture code whose own failure paths are untested;
- CI filters that omit maintained suites;
- line coverage used as a substitute for branch, contract, or mutation evidence.

## Evidence packet

For a review, record:

- intended behavior and risk boundary;
- source files and test files inspected;
- authoritative local and CI commands;
- fresh exit codes, pass, fail, and skip counts;
- available line and branch coverage, with tool and version;
- negative-control or mutation results for critical paths;
- known environment limits and unexecuted suites.

Use a single-agent multi-perspective pass when several concerns need judgment. Use a fresh-context Codex reviewer only when repository policy or the user requires independent review. Give any reviewer the bounded evidence packet above.

## Priority model

- P0: tests can pass while destructive, security-sensitive, irreversible, or release-blocking behavior is wrong.
- P1: a likely regression in a core contract, failure path, or CI gate would not be detected.
- P2: meaningful boundary, portability, or maintainability coverage is missing, but current core behavior has stronger protection.
- P3: clarity, duplication, naming, or low-risk completeness improvement.

Do not manufacture findings to fill a priority level. State what is already well tested.

## Report format

Lead with the current test posture and highest-risk consequence. Then provide:

1. Findings ordered P0 through P3, each with source and test citations, evidence, consequence, and the closure test.
2. CI and local-suite agreement or drift.
3. Coverage and mutation evidence, including what the numbers do not prove.
4. Well-tested contracts.
5. A phased remediation plan with verification commands and residual uncertainty.

Keep observed facts separate from hypotheses. Never claim adequate coverage from a passing suite or a percentage alone.
