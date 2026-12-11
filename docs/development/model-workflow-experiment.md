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

The corpus contains one deterministic local fixture and 27 replayable tasks from
accepted Cortex history. The accepted historical patch is an oracle and source
of objective evidence, not a rule that only the historical implementation can
pass. The manifest is explicitly not ready for paid runs: it overrepresents one
repository, and commit subjects are not complete sanitized specifications. It
cannot support cross-project or organizational generalization claims.

The v1 scorer is also an instrumentation-gate scorer. It proves that artifact
identity, evidence integrity, repair history, and reconstruction work. It is not
a substitute for frozen task-specific correctness rubrics.

The v2 corpus and scorer are the benchmark-readiness calibration set. They keep
v1 immutable and add five complete sanitized task specifications, exact base and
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

`pricing-api-equivalent-v1.json` freezes public standard-tier assumptions for
exact Claude Sonnet 5, GPT-5.6 Sol, and Grok 4.6 billing routes. It stores source
URLs, retrieval date, token semantics, route, tier, cache rates, and the OpenAI
long-context threshold. It remains `paid_run_ready: false`. An invocation whose
exact model, route, tier, or cache-write duration is unknown cannot be priced by
substitution. Subscription charges and private discounts are not experiment
costs.

## Provider record/replay gate

`adapter-qualification-v1.json` binds the parser version, local CLI versions,
synthetic provider-contract fixture paths, and their capture-time SHA-256
digests. The offline replay command requires those expected digests and never
discovers or invokes a provider binary:

```bash
python -m claude_ctx_py.experiment qualify-adapters \
  --qualification data/model-workflow-experiment/adapter-qualification-v1.json
```

Claude and Grok model identity is accepted only from an exact one-entry
`modelUsage` map. Codex `exec --json` does not report a resolved model in the
qualified normal event stream, so replay records `model: null`. A future Codex
capture must retain the requested full model, exact command configuration, CLI
version, and executable digest as invocation-side evidence. It must not present
that requested identity as provider-resolved identity.

Provider session and request identifiers remain distinct in normalized output.
Well-formed unsuccessful terminal records preserve any reported token and cost
measurements. Malformed, ambiguous, contradictory, mutated, or unpriced records
fail closed. Grok CLI envelopes are a separate contract from raw Amazon Bedrock
responses.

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
7. Every provider adapter passes a record-only canary for its exact CLI/API
   version, model, and billing route. Raw stdout and stderr must be hashed before
   parsing, then reproduce the same normalized record during offline replay.
8. A canary records the invocation start before launch, uses an isolated state
   directory and nonce-only prompt, disables tools and fallback, and enforces
   hard timeout and output limits. It never contributes to benchmark scores.

The v2 calibration set and offline adapter fixtures do not lift this blocker.
The corpus remains Cortex-only, and no live provider canary has qualified the
adapters. These artifacts are instrumentation gates, not evidence for a model
ranking.

### Record-only canary harness

`claude_ctx_py.experiment.canary` implements the separate provider-canary
lifecycle. It writes a global append-only `canary-events.jsonl` ledger and
private per-run raw stdout, stderr, and record artifacts under
`canaries/<run_id>`. The `provider-canary-v1` event contract is frozen in
`data/model-workflow-experiment/provider-canary-event-v1.schema.json`.

The runner persists and fsyncs `canary.started` before process launch, uses an
exact absolute executable plus SHA-256, provides an isolated working directory
and scrubbed environment, kills the process group on timeout, hashes raw output
before parsing, detects repository mutation including changes to an already
dirty file, and supports digest-bound offline replay. Canary records are
explicitly rejected by the benchmark scorer.

Deterministic fake-provider tests cover success, timeout, nonzero exit,
malformed output, nonce mismatch, output overflow, repository mutation,
executable mismatch, replay, event schema validation, and readiness evidence
binding. These tests do not qualify a real provider or authorize paid work.

Authenticated canaries remain blocked. In particular, the pinned Codex CLI
does not provide a hard output-token or dollar cap, and generic caller-supplied
arguments are not an authorized paid-provider interface. Provider-specific
argument builders, runtime version checks, exact credential-route isolation,
and a frozen pricing identity must land before a real canary is attempted.

### Frozen provider preflight contracts

`data/model-workflow-experiment/canary-specs-v1.json` freezes the currently
observed CLI identities and the provider-specific preflight status. Builders
accept semantic inputs rather than arbitrary argument vectors, seal the full
contract with a SHA-256 digest, pin the exact executable and configuration
content, probe the pinned executable in an isolated credential-free directory,
and expose credential names without retaining credential values. The runner
repeats this preflight internally before launch and rejects undeclared
environment overrides.

The current manifest deliberately leaves `paid_run_ready` false:

- Claude Code is now 2.1.282, so the adapter qualification captured for 2.1.278
  cannot be reused. Its Bedrock route also lacks a frozen exact pricing record,
  and the CLI has no verified hard retry or turn cap.
- Codex 0.146.0 has no verified hard output-token or dollar cap, and its JSONL
  terminal record does not establish the resolved model identity.
- Grok 1.0.34 has no frozen isolated configuration or bound credential route in
  the manifest, and no verified hard dollar or account cap.

These are explicit blockers, not inferred provider failures. No authenticated
provider call is required to validate this gate. Deterministic fixtures cover
contract mutation, version drift, credential isolation, traversal rejection,
launch failure, timeout, output limits, repository mutation, raw evidence
hashing, replay, scoring exclusion, and readiness binding.
