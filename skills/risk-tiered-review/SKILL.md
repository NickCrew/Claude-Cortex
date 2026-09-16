---
name: risk-tiered-review
description: >-
  Use when deciding how much review and testing a change needs before
  committing or opening a PR. Classifies a change into Tier A (local), Tier B
  (behavioral), or Tier C (controlled) risk, defines what a review packet
  contains, runs exactly one bounded review pass after implementation and
  testing, and sets the test-balance and outside-LLM policy. Trigger on "how
  much review does this need," "what tier is this change," "do I need a
  review packet," "is this test enough," or before closing out a change that
  touches auth, migrations, evidence semantics, or durable writes.
keywords:
  - risk tier
  - review packet
  - bounded review pass
  - test balance
  - review scope
  - P0 P1 findings
  - outside models
  - tier A tier B tier C
---

# Risk-Tiered Review

## Overview

Right-size review and test effort to the risk of the change instead of applying one review process to everything. A docs typo and an auth change do not get the same scrutiny. This skill covers four decisions:

1. What evidence a change needs to hand off (review packet).
2. How much review and testing that evidence requires (risk tier).
3. How the author's own review pass is bounded, so it converges instead of restarting.
4. Where outside LLMs fit, which is nowhere near approval authority.

## Review packet

Each change supplies:

- Intended outcome
- Relevant diff
- Affected contracts or invariants
- Commands run with fresh exit codes
- Known gaps and non-goals
- Desktop and 390px evidence for UI changes

Routine work does not need a permanent review report. The packet is what you hand off for review, not an artifact to preserve.

## Risk tiers

**Tier A, local** — docs, CSS, copy, isolated presentation logic.
Author reviews the diff and runs focused checks plus `git diff --check`.

**Tier B, behavioral** — APIs, collectors, projections, shared UI state, and persistence reads.
Add focused tests, typecheck, build when relevant, and one test-gap review.

**Tier C, controlled** — authentication, migrations, evidence semantics, durable writes, deployments, and destructive actions.
Add the full relevant suite, backup and plan/apply/verify controls, plus explicit approval before execution.

## One bounded review pass

The author reviews the final diff after implementation and testing:

- Trace the success path and material failure paths.
- Check changed trust boundaries and error behavior.
- Confirm tests prove behavior, not mocks.
- Record findings only when backed by a file and line, a failed command, a violated contract, or reproducible behavior.

P0 and P1 findings get fixed. The closure pass checks those fixes and their affected surface only — it does not restart a general review.

New closure blockers are allowed only for a defect introduced by the fix itself, or a direct security, authorization, data-loss, or correctness problem.

## Test balance

Write tests now for:

- Security and authorization
- Durable or destructive writes
- Operational conclusions that could direct an unsafe action
- External-data boundaries
- Silent or inconsistent state transitions
- Confirmed regressions
- Shared derivation used by multiple surfaces

For ordinary UI work, the default is:

- One focused derivation test
- One browser test for the operator outcome
- One material failure-state test
- Desktop and mobile visual checks when layout changes

Additional tests can wait when the failure is visible, reversible, covered by an underlying contract, and cheaper to address later. A deferred test needs a credible return trigger — otherwise discard the suggestion instead of building a test-debt warehouse.

## Outside models

Claude, Grok, remote Codex, and other outside LLMs are not reviewers, approval authorities, or release gates. Consult them only when explicitly requested, and reproduce any claim they make through code, tests, or source evidence before it counts as verified.
