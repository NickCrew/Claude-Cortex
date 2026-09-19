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

The v2 corpus and scorer are the benchmark-readiness calibration set. They keep
v1 immutable and add six complete sanitized task specifications, exact base and
accepted control revisions, allowed artifact surfaces, consequence levels, and
task-specific required check IDs. The checks are implemented by the separately
hashed `calibration-checks-v1.py` evaluator. The accepted historical revisions
must pass, their base revisions must fail, and marker-only near misses must fail.
The historical patch is a positive control, not a byte-for-byte requirement.

Calibration checkouts are produced with `git archive`. They contain no `.git`
directory or shared object database, so a worker cannot inspect the accepted
revision through local Git history. A benchmark worker receives only its public
`task_spec` and the exported base tree. The accepted revision, evaluator script,
and scorer manifest stay outside the worker-readable checkout.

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

The fixture invokes a pinned local fake-provider subprocess five times, parses
its structured responses, and records a false first completion claim, failed
first verification, bounded repair, successful second verification, and
`accepted_after_repair`. Its costs and tokens are deterministic fake values.

Run the calibration positive and negative controls locally:

```bash
state_dir="$(mktemp -d "$HOME/tmp/model-workflow-calibration.XXXXXX")"
python -m claude_ctx_py.experiment calibrate \
  --repository . \
  --state-dir "$state_dir/accepted" \
  --corpus data/model-workflow-experiment/corpus-v2.json \
  --scorer data/model-workflow-experiment/scorer-v2.json \
  --revision-source accepted
python -m claude_ctx_py.experiment calibrate \
  --repository . \
  --state-dir "$state_dir/base" \
  --corpus data/model-workflow-experiment/corpus-v2.json \
  --scorer data/model-workflow-experiment/scorer-v2.json \
  --revision-source base
```

Both commands return success only when every control matches its expected
disposition. The runner verifies frozen manifest and checker digests, scrubs
provider and cloud credential variables, enforces required artifacts, and
rejects changed paths outside the task's allowed surface.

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

The v2 calibration set does not lift this blocker. It remains Cortex-only, has
no real-provider pricing, and has not qualified real provider adapters. It is a
small calibration gate, not evidence for a model ranking.
