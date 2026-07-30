---
name: systematic-debugging
description: Use when encountering a bug, test failure, build failure, integration failure, or flaky/unexpected behavior, before proposing any fix - selects a mode (containment, diagnose-only, or authorized repair), establishes an evidence baseline, localizes the failure, tests one hypothesis at a time, confirms the causal chain, then implements a single fix with regression evidence appropriate to the affected layer
keywords:
  - unexpected behavior
  - test failure
  - build failure
  - integration failure
  - flaky behavior
  - debug before repair
file_patterns:
  - '**/*_test.py'
  - '**/test_*.py'
  - '**/tests/**/*.py'
  - '**/*.test.ts'
  - '**/*.test.js'
confidence: 0.8
---

# Systematic Debugging

## Overview

Guessing at fixes wastes time and creates new bugs. This skill sequences
debugging work so you understand a failure — including whether it's safe to
keep investigating at all — before you change anything.

**Core principle:** Select a mode first. Then gather evidence, localize,
form and test one hypothesis at a time, confirm the causal chain, and only
then implement — matched to what's actually authorized.

## Phase 0: Select Mode and Authority

Before anything else, answer three questions:

| Question | If yes |
|---|---|
| Is user impact active right now? | Route to `incident-response` for containment first. Diagnose after the bleeding stops, using preserved evidence. |
| Is this a diagnose-only request (no edit authorization)? | Gather evidence and report cause. Do not implement, even if the fix looks obvious. |
| Is repair authorized? | Proceed through this workflow to Phase 5. |

An active incident always wins the gate — containment before extended
diagnosis, even mid-investigation. A diagnose-only request stays read-only
through the entire workflow; producing an unrequested fix is a failure mode,
not a bonus.

## Phase 1: Establish the Evidence Baseline

- Read the complete error, including stack traces, warnings, and exit codes
  — not just the first line.
- Capture environment, version, time window, and affected scope.
- Reproduce it when doing so is safe and useful.
- If reproduction is intermittent or unsafe (shared CI infra, production
  data), gather observations from existing logs/metrics/traces instead of
  guessing at a repro.
- Review recent changes: diffs, deploys, config, dependency versions,
  environmental drift.

## Phase 2: Localize the Failure

- Compare a working case against the failing case; list every difference,
  however small.
- Inspect the boundaries between components before assuming which one is at
  fault.
- Prefer existing logs, metrics, traces, and read-only queries over adding
  new instrumentation.
- **Load `root-cause-tracing`** when the symptom is observed at a distance
  from its source — a different function, service, boundary, or time than
  where the bad value or state originated. Skip it when the cause is
  visible in the same place as the symptom; invoking the tracing workflow
  there is pure overhead.

## Phase 3: Maintain a Hypothesis Ledger

For each hypothesis, record:

| Claim | Supporting evidence | Refuting evidence | Discriminating test | Result | Next decision |
|---|---|---|---|---|---|

- State the claim specifically: "X is the cause because Y," not "maybe X."
- Test one discriminating variable at a time — never bundle two changes to
  see if either fixes it.
- A refuted hypothesis is progress, not failure: record it and move to the
  next one with what you learned.

## Phase 4: Confirm the Causal Chain

Before implementing, state:
- How the trigger produces the mechanism, and how the mechanism produces
  the symptom.
- Contributing conditions — anything else that had to be true.
- Detection/escape gap — why this wasn't caught earlier.
- Uncertainty, explicitly, wherever it exists.

Correlation, timing, and "the workaround made it go away" are not causation
on their own. If your only evidence is one of those, say so and treat the
hypothesis as unconfirmed rather than proven.

## Phase 5: Plan and Implement an Authorized Repair

Only after Phase 4 is confirmed, and only if repair was authorized in
Phase 0:

- Establish regression evidence appropriate to the affected layer — an
  automated test for application code, a deterministic probe or replay for
  timing-sensitive code, a contract check for an API boundary, a read-only
  query for a data issue, a monitored canary for infrastructure. Don't force
  a unit test where the layer doesn't support one.
- Implement one causal fix. No bundled refactoring, no unrelated cleanup.
- Add guards at ownership boundaries and before irreversible side effects —
  not defense-in-depth padding at every layer regardless of relevance.
- Preserve a rollback path for anything operational.

## Phase 6: Verify and Report

- Re-run the original reproduction or equivalent regression evidence.
- Run the relevant regression suite, not just the new check.
- Confirm the actual symptom and system state are resolved — a green test
  suite that doesn't touch the failing path proves nothing.
- Report: diagnosis, evidence, the fix, remaining uncertainty, and what
  would prevent recurrence.

## Escalation Checkpoint: Three Rejected Attempts

After three rejected hypotheses or repair attempts, stop changing the
system and:

1. Summarize every hypothesis tried and its result.
2. Revalidate the reproduction and environment — confirm you're still
   chasing the same failure.
3. Check for missing observability, multiple interacting causes, an
   external dependency, state leakage between runs, or environmental drift.
4. Treat "the architecture is wrong" as one hypothesis to test, not the
   default conclusion.
5. Escalate for an architectural discussion only when evidence actually
   shows systemic coupling, a broken ownership boundary, or repeated
   cross-system failure — not merely that three attempts didn't work.

Most repeated-failure situations are missing evidence, not bad
architecture. Widen the investigation before you widen the blast radius.

## Diagnostic Safety Rules

- Prefer read-only evidence sources before adding any new instrumentation.
- Log set/unset status for secrets and tokens, never raw values.
- Explicitly redact credentials, customer data, and other sensitive
  payloads before they reach a log line.
- Bound any added logging, with a documented removal path (follow-up
  commit or feature flag) — don't leave debug instrumentation live.
- Use least-privilege access for diagnostic queries.
- Never mutate production merely to improve observability without
  explicit authorization.
- Record provenance (source, timestamp, identifier) for every external
  observation you rely on.

## End-to-End Example

A checkout API intermittently returns a stale total. Phase 0: no active
incident, repair authorized. Phase 1: reproduced 1-in-20 by replaying a
captured request; confirmed a cache read happens before a pending write
commits. Phase 2: localized to the pricing-cache boundary, not the API
handler — loaded `root-cause-tracing` since the stale value originates in
a different service than where it's observed. Phase 3: hypothesis "cache
TTL is too long" was refuted (TTL is 200ms, well under the observed
staleness window); hypothesis "cache read isn't waiting on the write's
commit ack" was confirmed with a discriminating test that delayed the write
ack and reproduced the staleness on demand. Phase 4: trigger is a write
under load, mechanism is a read racing an unacknowledged write, no
contributing conditions beyond load, detection gap is no cache-consistency
test existed. Phase 5: added a write-then-invalidate step (not a longer
TTL), with a contract test asserting read-after-write consistency. Phase 6:
replayed the original captured request 50 times with the fix — zero stale
reads, full regression suite green.

## Common Mistakes

| Mistake | Instead |
|---|---|
| Skipping Phase 0 during an active incident | Contain first; diagnosis waits |
| Implementing during a diagnose-only request | Report cause, propose the fix, wait for authorization |
| Bundling two changes to test one hypothesis | One discriminating variable per test |
| Calling three failures "bad architecture" | Run the escalation checklist before concluding that |
| Forcing a unit test on an infra-layer bug | Match regression evidence to the affected layer |
| Logging a raw token "just to check" | Log set/unset status; redact by default |
