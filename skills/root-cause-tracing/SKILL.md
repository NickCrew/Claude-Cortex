---
name: root-cause-tracing
description: Use when a symptom is observed at a distance from its source - a bad value, wrong state, or failure whose origin is upstream across calls, services, queues, databases, jobs, or deployments - and you need to trace backward through that chain to find the trigger, mechanism, and contributing conditions rather than patching where the symptom surfaced
keywords:
  - deep stack
  - wrong value origin
  - upstream cause
  - causal chain
  - correlation id
  - distributed trace
  - state provenance
  - test pollution
confidence: 0.82
---

# Root Cause Tracing

## Overview

A symptom observed at point B is often caused by something that happened at
point A, one or more boundaries upstream: a function call, a service
request, a queued message, a database write, a scheduled job, a
configuration change, or a deployment. Fixing at B treats the symptom.
Tracing to A and fixing there (while still validating at B) fixes the cause.

**Core principle:** Trace backward, one boundary at a time, recording
evidence at each step, until the chain from trigger to symptom is supported
by what you actually observed — not by what seems plausible.

## When to Use

Use when:
- The symptom appears somewhere other than where the bad value or state
  originated.
- The call chain, service chain, or data lineage is not immediately obvious
  from the error site.
- You need to identify which upstream call, event, deploy, or config change
  introduced bad state.

**Do not use** when the cause is visible in the same function or the same
few lines as the symptom — there is no chain to trace, and invoking this
workflow only adds overhead. Fix it directly.

## The Tracing Workflow

### 1. Capture the Symptom

Record precisely, before doing anything else:
- The exact error or observed behavior (verbatim message, not a paraphrase).
- Affected scope (one user, one tenant, all traffic, one region).
- Time window (when it started, whether it's ongoing or historical).
- Environment and version (prod/stage/dev, deploy SHA or release tag).
- Reproduction status (reliably reproducible, intermittent, or one-off).

### 2. Find the Immediate Mechanism

What operation, directly and without any intermediate step, produced the
symptom? Read the actual code or query at the failure site — not what you
assume it does.

### 3. Trace One Boundary Upstream

Follow the value, request, event, state transition, deployment, or
configuration to whatever produced it: the caller, the upstream service, the
message producer, the job that wrote the row, the config source, or the
release that shipped the change. Move exactly one boundary per step — don't
skip ahead on assumption.

### 4. Record Boundary Evidence

At each boundary, capture in the evidence ledger:

| Field | What to record |
|---|---|
| Source | The specific function, service, job, or commit |
| Timestamp | When this boundary produced the value/event/change |
| Identifier | Request ID, correlation ID, transaction ID, or commit SHA |
| Observed input | What this boundary received |
| Observed output | What this boundary produced |
| Confidence | Confirmed by log/data, or inferred |

### 5. Repeat Until the Chain Is Supported

Continue tracing through calls, services, queues, databases, scheduled jobs,
and release state until you reach a boundary where the evidence stands on
its own — a config value that was wrong, a deploy that changed behavior, an
upstream caller that passed bad input. Distributed systems commonly require
crossing several of these boundary types in one trace; see
`references/distributed-boundaries.md` for a worked multi-service example.

### 6. Handle Dead Ends Safely

If a boundary can't be confirmed (missing logs, no correlation ID, data
already overwritten), do one of the following — never assume:
- Add bounded, read-only-first instrumentation at that specific boundary
  (see Instrumentation Safety below), then re-run and re-check.
- Look for another source of truth at the same boundary (backup, replica,
  audit table, alternate log stream).
- Report the evidence gap explicitly: state what you tried, what's missing,
  and what would resolve it. An unconfirmed link in the chain is uncertainty,
  not proof of either the upstream or the downstream side.

**Never relabel uncertainty as proof.** "The chain probably continues this
way" is not the same as "the chain continues this way, confirmed by X."

### 7. State the Causal Chain

Once the chain is supported, report it as separate parts, not one collapsed
"root cause":
- **Trigger** — what initiated the sequence (the input, event, deploy, or
  change that started it).
- **Mechanism** — how the trigger produced the observed symptom.
- **Contributing conditions** — anything else that had to be true for the
  trigger to reach the symptom (a missing check, a race window, a config
  default).
- **Detection/escape gap** — why this wasn't caught earlier (no validation
  at that boundary, no alert, no test coverage).

If evidence shows multiple contributing causes rather than one linear chain,
report them as such. Don't compress interacting causes into a single cause
to make the report tidier.

### 8. Verify Forward

Walk the chain forward from the confirmed trigger and show that it actually
produces the observed symptom through the path you traced. If it doesn't
reproduce the symptom, the chain is incomplete or wrong — go back to step 5.

## Evidence Ledger Template

```
Symptom: <exact observed error/behavior>
Scope: <affected users/tenants/traffic>  Window: <start> – <end/ongoing>

Boundary 1: <source>
  timestamp=<>  id=<correlation/request/commit id>
  input=<>  output=<>  confidence=<confirmed|inferred>

Boundary 2: <source>
  ...

Chain:
  trigger=<>
  mechanism=<>
  contributing_conditions=<>
  detection_gap=<>
  evidence_for=<>  evidence_against=<>
```

## Instrumentation Safety

When manual tracing hits a dead end and you add instrumentation:
- **Read-only first.** Prefer existing logs, metrics, traces, and read-only
  queries before adding new logging or probes.
- **Redact.** Never log tokens, credentials, full customer records, or
  payment data. Log presence/absence (`token=SET`) or a hash, not the value.
- **Bounded.** Scope instrumentation to the specific boundary under
  investigation, and note how and when it will be removed (a follow-up
  commit, a feature flag, a TTL).
- **Least privilege.** Use read-only credentials wherever the data source
  supports them; don't escalate access to add a trace.
- **No production mutation.** Don't write, delete, or reset state to test
  a theory. Investigate the state that exists.

## Finding Which Test Causes State Pollution

When a test suite leaves behind unwanted files or state and it's unclear
which test is responsible, use `scripts/find_polluter.py`:

```bash
python3 skills/root-cause-tracing/scripts/find_polluter.py \
  --check-path .tmp-export \
  --test-dir . \
  --pattern 'src/**/*.test.ts' \
  --test-command 'npm test {test}'
```

This isolates each matching test file and checks for the pollution marker
after each run, reporting the exact test and command that produced it. It
fails distinctly on zero matches, on pollution that exists before the scan
starts, and on a test-command failure (which is not the same thing as a
polluter). See the script's `--help` for isolated single-test and
prefix-bisection modes.

## Key Principle

**Never fix just where the symptom appears.** Trace backward until the
chain from trigger to symptom is supported by evidence, state trigger,
mechanism, contributing conditions, and detection gap separately, and verify
the chain reproduces the symptom before calling it done.
