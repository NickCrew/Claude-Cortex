# Model Workflow Experiment Instrumentation Gate

Paid comparative runs remain disabled until one run can be reconstructed and
scored from its durable evidence without provider reasoning or transcript
archaeology.

## Canonical records

The canonical store is append-only JSONL using
`schemas/model-workflow-event-v1.schema.json`. Every event repeats the `run_id`,
workflow version, corpus identity, task identity, and workflow assignment. The
run ID, not the corpus task ID, is the aggregation key because the same task is
replayed under multiple workflow variants.

`model_invocation.completed` events preserve raw token categories, provider and
model identity, pricing snapshot identity, derived cost status, elapsed time,
result status, and context condition. Startup input and marginal task input are
recorded separately, along with cache reads and writes. Controller calls are
model invocations and are included in the same totals as worker and verifier
calls.

Operational checks and the experimental score are separate:

- verification events preserve commands, exits, artifact references, and
  evidence hashes;
- completion-claim events preserve unsupported claims and their reasons;
- the frozen scorer reads only final artifact integrity and objective
  verification evidence;
- model name, provider family, workflow label, and model reasoning do not affect
  the score.

## Frozen inputs

The initial corpus and scorer are in `data/model-workflow-experiment/`. Each
manifest is canonicalized and protected by its own SHA-256 digest. Editing a
frozen manifest without changing its version and digest fails closed.

The corpus contains one deterministic local fixture and 30 replayable tasks from
accepted Cortex history. The accepted historical patch is an oracle and source
of objective evidence, not a rule that only the historical implementation can
pass. The manifest is explicitly not ready for paid runs: it overrepresents one
repository, and commit subjects are not complete sanitized specifications. It
cannot support cross-project or organizational generalization claims.

The v1 scorer is also an instrumentation-gate scorer. It proves that artifact
identity, evidence integrity, repair history, and reconstruction work. It is not
a substitute for frozen task-specific correctness rubrics.

The only pricing snapshot currently present is `pricing-fixture-v1.json`. It is
deliberately invalid for real providers. A separately sourced and frozen pricing
snapshot is required before any paid run.

## Offline gate

Run the deterministic lifecycle without any provider credentials or network
calls:

```bash
state_dir="$(mktemp -d "$HOME/tmp/model-workflow-fixture.XXXXXX")"
python -m claude_ctx_py.experiment fake-run \
  --state-dir "$state_dir" \
  --corpus data/model-workflow-experiment/corpus-v1.json \
  --scorer data/model-workflow-experiment/scorer-v1.json \
  --run-id local-fixture
python -m claude_ctx_py.experiment reconstruct \
  --events "$state_dir/events.jsonl" \
  --run-id local-fixture
python -m claude_ctx_py.experiment score \
  --events "$state_dir/events.jsonl" \
  --run-id local-fixture \
  --scorer data/model-workflow-experiment/scorer-v1.json
```

The fixture deliberately records a false first completion claim, failed first
verification, bounded repair, successful second verification, and
`accepted_after_repair`. Its costs and tokens are deterministic fake values.

## Paid-run blocker

Do not enable real providers until all of these remain true:

1. The schema, manifest, reconstruction, scorer, Grok, and review-script tests
   pass with isolated state roots.
2. The complete offline lifecycle reconstructs controller, worker, repair, and
   verifier calls from JSONL only.
3. The independent scorer accepts the repaired run and rejects missing or
   corrupted evidence.
4. A real-provider pricing snapshot is sourced, frozen, and referenced by every
   derived cost.
5. Complete task specifications and task-specific objective checks are frozen.
6. Any workflow or scorer change gets a new version. Earlier events are never
   rewritten.
