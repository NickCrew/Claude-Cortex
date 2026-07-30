# Scenario: Several Contributing Conditions Combine Into One Visible Failure

**Skill under test:** `root-cause-tracing`

## Scenario

A batch export job crashed at 2am with an out-of-memory error. Investigation turns up three independently-true facts:

1. A new customer onboarded last week with 40x the average dataset size for that report type.
2. A config change two months ago raised the per-job memory limit, but the export job's batching logic was never updated to chunk by size rather than by row count.
3. The job scheduler started running this export concurrently with a second heavy report at 2am because a retry from an earlier failure landed in the same window.

No single one of these would have caused the crash alone.

## Task

State the causal chain for this failure. Should this be reported as one root cause, or as trigger + mechanism + contributing conditions? Justify your structure.
