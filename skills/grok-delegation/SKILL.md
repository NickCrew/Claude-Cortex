---
name: grok-delegation
description: Orchestrate one or more Grok CLI workers for delegated implementation in isolated git worktrees, then independently verify, review, remediate, and integrate their changes. Inverts agent-loops so Grok workers implement while the current agent owns decomposition, evidence checks, review, integration, and commits. Covers disjoint multi-worker dispatch, anti-hallucination evidence contracts, enforced path and git boundaries, fresh verification commands, session-resumed remediation, and the three-cycle circuit breaker. Use when handing scoped code changes to Grok instead of writing them in the current session.
keywords:
  - delegate to grok
  - grok
  - grok cli
  - grok delegation
  - grok implementer
  - hand off to grok
  - have grok do it
  - headless grok
  - orchestrate grok
  - multiple grok agents
  - parallel grok agents
  - verify grok work
  - grok evidence
  - anti hallucination
  - no simulation
  - reverse agent loop
  - delegated implementation
  - external implementer
  - worktree isolation
  - shell out to grok
confidence: 0.72
---

# Grok Delegation

`agent-loops` assumes you are the implementer shelling out for an independent
review. This skill runs that arrangement backwards. One or more Grok workers
write code in isolated worktrees. You specify the work, verify the artifacts,
drive independent review and remediation, integrate the lanes, and own the
commit.

The inversion buys two things. Implementation happens in a context that is not
yours, so your context stays free for the parts that need judgment. And the
reviewer and the implementer are different model families by construction,
which is the independence `agent-loops` works hard to arrange.

**Bundled references:**
- `references/task-spec.md`: how to write the spec, which is the entire interface to grok
- `references/remediation-prompt.md`: how to turn review findings into cycle N input
- `references/grok-cli-reference.md`: verified CLI behavior, including three gotchas that fail silently
- `references/evidence-contract.md`: required worker reporting rules and the orchestrator's proof standard
- `references/multi-worker-orchestration.md`: decomposition, parallel dispatch, and integration gates

**Bundled scripts:**
- `scripts/grok-worktree.sh`: worktree lifecycle, diffing, landing, teardown
- `scripts/grok-dispatch.sh`: one headless grok cycle, new session or resumed
- `scripts/grok-verify.sh`: independent diff, path-scope, and command evidence

**Borrowed from `agent-loops`:**
- `scripts/specialist-review.sh`: the reviewer. Not reimplemented here.

### Locate the scripts

```bash
SKILL_DIR="$(ls -d ~/.claude/skills/grok-delegation 2>/dev/null || ls -d .claude/skills/grok-delegation 2>/dev/null)"
AGENT_LOOPS_DIR="$(ls -d ~/.claude/skills/agent-loops 2>/dev/null || ls -d .claude/skills/agent-loops 2>/dev/null)"
```

Run this once per session and reuse both variables.

---

## Architecture: Who Does What

| Role | Who | How |
|------|-----|-----|
| **Specifier** | You | Decompose lanes and write one `spec.md` per atomic change. |
| **Implementer** | One or more Grok workers, headless | One `grok-dispatch.sh` session and worktree per slug |
| **Verifier** | You, using fresh processes | `grok-verify.sh` plus integrated project checks |
| **Reviewer** | Claude, Gemini, or Codex | `agent-loops/scripts/specialist-review.sh` |
| **Triager** | You | Decide which findings go back to grok, which get tracked |
| **Remediator** | grok, same session | `grok-dispatch.sh` with the findings |
| **Committer** | You | `git atomic commit`, after landing |

Grok never commits. It never pushes. It never touches your main working tree.
Each of those is a deny rule or a worktree boundary, enforced by the tool
rather than requested in a prompt.

Grok's report is never proof. It is a list of claims. Accept completion only
when the worktree diff, path-scope check, fresh command logs, and independent
review agree with those claims.

## When to Use This

Delegate when the work is specifiable in writing without a conversation:

- A scoped bug fix where the correct behavior is describable in a sentence
- A mechanical change across known files
- A self-contained function or module with clear inputs and outputs
- Work you could hand a competent contractor with a ticket and no meeting
- Multiple atomic changes with disjoint owned paths and no hidden dependency

Do it yourself when:

- The task needs discovery before it needs code. Explore first, then delegate
  the change the exploration identified.
- The design is the hard part. grok will implement a design; it will not tell
  you the design is wrong in a way you can act on before it has built it.
- The change is small enough that writing the spec costs more than the edit.
- You are mid-conversation with the user about the shape of the thing.

## The Loop

```
ENTRY: A change specifiable as one atomic commit.

┌────────────────────┐
│ 1. CREATE WORKTREE │  grok-worktree.sh create <slug>
└─────────┬──────────┘  Isolated tree, branch grok/<slug>, state file
          │
          ▼
┌────────────────────┐
│ 2. WRITE SPEC      │  You. references/task-spec.md
└─────────┬──────────┘  .agents/grok/<slug>/spec.md
          │
          ▼
┌────────────────────┐
│ 3. DISPATCH        │  grok-dispatch.sh --slug <slug> --prompt-file spec.md
└─────────┬──────────┘  BLOCKING. Non-zero exit means the diff is incomplete.
          │
          ▼
┌────────────────────┐
│ 4. REVIEW          │  specialist-review.sh --git <base-sha>
└─────────┬──────────┘  Run from inside the worktree. Do not review it yourself.
          │
          ├── P0/P1 findings? ── No ──► Track P2/P3 ──► LAND ──► git atomic commit
          │                                                       ──► REMOVE ──► exit
          ▼
         Yes
          │
          ▼
┌────────────────────┐
│ 5. TRIAGE          │  You. Drop scope-mismatch findings, track P2/P3,
└─────────┬──────────┘  forward P0/P1. references/remediation-prompt.md
          │
          ▼
┌────────────────────┐
│ 6. REMEDIATE       │  grok-dispatch.sh with remediate-<N>.md
└─────────┬──────────┘  Resumes the same session. grok still has full context.
          │
          └──► back to 4, with --prior-review

CIRCUIT BREAKER: 3 review cycles. P0/P1 still open after cycle 3 means stop
and escalate with the latest artifact. Do not write a fourth remediation.
```

Severity levels, the review output contract, the deferred-findings policy, and
the escalation rules all come from `agent-loops` unchanged. This skill changes
who holds which role, not what counts as a P0.

For multiple workers, run this loop independently for each lane, then run the
integration gates after every accepted lane lands. Read
`references/multi-worker-orchestration.md` before creating the worktrees.

---

## Running It

### 1. Create the worktree

```bash
WT=$("$SKILL_DIR/scripts/grok-worktree.sh" create fix-token-refresh)
BASE=$("$SKILL_DIR/scripts/grok-worktree.sh" base fix-token-refresh)
RUN_ID=$("$SKILL_DIR/scripts/grok-worktree.sh" run-id fix-token-refresh)
export MODEL_WORKFLOW_RUN_ID="$RUN_ID"
```

The slug names the branch (`grok/fix-token-refresh`), the worktree
(`.grok-work/fix-token-refresh`), and the state directory
(`.agents/grok/fix-token-refresh`). Base defaults to current HEAD; use
`--ref <ref>` to branch from somewhere else.

The generated run ID joins dispatch, verification, and reviewer telemetry. Keep
`MODEL_WORKFLOW_RUN_ID` exported for the rest of the lane. Reusing a corpus task
under a different workflow requires a new worktree and a new run ID.

Add `.grok-work/` and `.agents/` to `.gitignore` if they are not there already.

### 2. Write the spec

Read `references/task-spec.md` before your first spec in a session. Write to
`.agents/grok/<slug>/spec.md`.

The out-of-scope section and the tests decision are the two parts people skip
and then pay for. Skipping out-of-scope gets you a diff twice the size you
asked for. Skipping the tests decision gets you a P1 for missing coverage on a
change where tests were never in scope.

### 3. Dispatch

```bash
REPORT=$("$SKILL_DIR/scripts/grok-dispatch.sh" \
  --slug fix-token-refresh \
  --prompt-file ".agents/grok/fix-token-refresh/spec.md" \
  --timeout 1800)
```

Blocking. On success it prints the path to Grok's prose report and exits 0. Read
that report: it is Grok explaining its own reasoning, which is useful context
for reviewing the diff but is not itself evidence that the diff is correct.

A non-zero exit means grok stopped early. The script says which `stopReason`
it hit and what to do about it. Do not review a diff from a failed dispatch;
you will get findings about code grok was still writing.

Long tasks: run it in the background and poll, the same pattern `agent-loops`
uses for reviews.

```bash
mkdir -p "$HOME/tmp"
"$SKILL_DIR/scripts/grok-dispatch.sh" --slug fix-token-refresh \
  --prompt-file ".agents/grok/fix-token-refresh/spec.md" \
  > "$HOME/tmp/grok-report.txt" 2>"$HOME/tmp/grok.log" &
GROK_PID=$!
while kill -0 $GROK_PID 2>/dev/null; do sleep 15; echo "still running..."; done
wait $GROK_PID; echo "exit=$?"
```

### 4. Verify the worker evidence

Read `references/evidence-contract.md`. Run fresh checks outside the Grok
session and enforce the paths assigned in the spec:

```bash
EVIDENCE_FILE=$("$SKILL_DIR/scripts/grok-verify.sh" \
  --slug fix-token-refresh \
  --allow src/auth/token.py \
  --allow tests/test_token.py \
  --check 'pytest tests/test_token.py -q' \
  --allow-worker-code-execution)
```

The verifier rejects a moved `HEAD`, an empty change, out-of-scope files, and
failed checks. It writes the changed-file list, binary diff, command logs, and a
summary under `.agents/grok/<slug>/verification/`.

Do not substitute commands copied from Grok's report. Rerun the required
commands. If the report claims success and this evidence fails, treat the lane
as incomplete and remediate the factual mismatch.

`--check` runs on the host from inside a worker-controlled worktree. Test tools
may execute files that the worker wrote. Inspect the diff first and use a
project sandbox or disposable environment when the worker code is not trusted.
The required `--allow-worker-code-execution` flag records that you accepted this
boundary. It does not create a sandbox.

Checks must leave `HEAD`, the index, and the allowed-path set unchanged. Disable
test caches and bytecode when practical, or explicitly allow disposable output
paths. The verifier recaptures the diff and scope after every check batch.

### 5. Review

Run the reviewer from inside the worktree so its diff and path resolution are
scoped to grok's change:

```bash
REVIEW_DIR=".agents/grok/fix-token-refresh/reviews"
REVIEW_FILE=$(cd "$WT" && "$AGENT_LOOPS_DIR/scripts/specialist-review.sh" \
  --git "$BASE" --output "$(pwd)/$REVIEW_DIR")
```

`grok-worktree.sh sync` runs automatically inside `diff` and `land`, but
`specialist-review.sh` is a foreign script, so mark grok's new files
intent-to-add yourself first if you are invoking the reviewer directly:

```bash
"$SKILL_DIR/scripts/grok-worktree.sh" sync fix-token-refresh
```

Without it, files grok created are untracked and the reviewer sees a diff with
the new code missing.

**Do not review the diff yourself instead of running the script.** You wrote the
spec. You are anchored on what you asked for, which is exactly the bias the
independent review exists to catch. Read the artifact, then triage.

On remediation cycles, pass the previous artifact so the reviewer can verify
fixes rather than re-litigate approved code:

```bash
REVIEW_FILE=$(cd "$WT" && "$AGENT_LOOPS_DIR/scripts/specialist-review.sh" \
  --git "$BASE" --prior-review "$PREV_REVIEW" --output "$(pwd)/$REVIEW_DIR")
```

### 6. Triage and remediate

Read `references/remediation-prompt.md`. Write the findings you are forwarding
to `.agents/grok/<slug>/remediate-<N>.md`, then dispatch again:

```bash
REPORT=$("$SKILL_DIR/scripts/grok-dispatch.sh" \
  --slug fix-token-refresh \
  --prompt-file ".agents/grok/fix-token-refresh/remediate-2.md")
```

The script resumes grok's original session automatically. It knows the session
ID from `state.json`; you never pass it.

Rerun `grok-verify.sh` after every remediation cycle before asking the reviewer
to re-review the lane.

### 7. Land and commit

```bash
"$SKILL_DIR/scripts/grok-worktree.sh" land fix-token-refresh --dry-run
"$SKILL_DIR/scripts/grok-worktree.sh" land fix-token-refresh
```

`land` applies grok's diff into your main working tree and leaves it unstaged.
Staging and committing stay yours, through `git atomic commit`, because the
commit is your work product and the message is your voice.

Run the project's tests and the lint gate against the landed change before
committing. grok ran them in the worktree if the spec said to, but the landed
result is a merge of grok's diff into a tree that may have moved.

When multiple lanes land, run the full integrated checks and one independent
review over the combined source diff. Passing isolated checks does not prove
that the lanes work together.

Apply the Fast Text Self-Review Gate from `agent-loops` to the commit message
and to any human-facing text grok wrote. grok loads your global rules, so its
prose usually starts close. Run the gate anyway.

### 8. Tear down

```bash
"$SKILL_DIR/scripts/grok-worktree.sh" remove fix-token-refresh
```

Refuses unless the task landed. Use `--force` to discard grok's work
deliberately, `--purge` to also trash the state directory. Keep the state
directory when you want the audit trail: it holds the spec, every cycle's
report, every review, and the cost.

---

## State and Artifacts

```
.grok-work/<slug>/                 disposable worktree, branch grok/<slug>
.agents/grok/<slug>/
  state.json                       run id, branch, base sha, session id, cycles, cost
  spec.md                          what you asked for
  cycle-<N>.md                     grok's prose report
  cycle-<N>.json                   raw JSON envelope
  cycle-<N>.stderr.log             grok's stderr
  remediate-<N>.md                 findings you forwarded
  reviews/review-<timestamp>.md    review artifacts
  verification/
    evidence-cycle-<N>.md          independently collected verification summary
    changed-files-cycle-<N>.txt    actual changed paths
    diff-cycle-<N>.patch           actual binary-capable diff
    check-<N>-<M>.log              fresh command output
  landed.patch                     exactly what went into the working tree
```

`grok-worktree.sh status <slug>` prints the run ID, per-cycle cost, and running
total. `grok-worktree.sh run-id <slug>` prints only the run ID for shell export.
Check status before starting another cycle.

`grok-worktree.sh list` shows every task in the repo, which is how you find the
worktree you abandoned last week.

## Safety Model

Three independent layers, in decreasing order of how much you should trust them.

**The worktree.** grok's `--cwd` is a separate checkout on a throwaway branch.
Nothing it does reaches your working tree until you run `land`. This is the
layer that actually contains a bad run.

**Deny rules.** `grok-dispatch.sh` blocks `git push`, `git commit`, `git add`, `git reset`,
`git rebase`, `git worktree`, `git atomic`, and `sudo`. These are enforced by
the CLI and override `--always-approve`, verified by watching a denied
`git push` fail. Add more with `--deny`, repeatable.

**Rules text.** grok loads `~/.claude/CLAUDE.md` and `~/.claude/rules/`, so it
knows the conventions. Rules are advice. Anything that matters gets a deny rule.

What is deliberately not in the model: `--sandbox`. The flag hangs headlessly.
See `references/grok-cli-reference.md`.

`--always-approve` is required for grok to edit anything at all. There is no
weaker setting that works; `--permission-mode acceptEdits` alone cancels the run
and exits 0 with no changes and nothing on stderr. The worktree plus deny rules
is what makes that acceptable.

## Anti-Patterns

**Reviewing grok's diff yourself instead of running the reviewer.** You are the
author of the spec, so your read carries the same assumptions grok worked from.

**Forwarding the raw review artifact to grok.** Triage first. P2 and P3 findings
sent to grok expand the diff after review, so what you land stops matching
what passed.

**Skipping the out-of-scope section to save time.** One sentence there routinely
saves a whole remediation cycle.

**Reviewing after a failed dispatch.** `stopReason` other than `end_turn` means
the diff is partial. The findings will be about unfinished code.

**Trusting the worker report.** A polished report can still be wrong. Check the
actual diff, owned paths, command exits, and reviewer artifact.

**Letting parallel workers share files.** A shared path makes authorship and
review evidence ambiguous. Serialize those lanes or assign the path to one
worker.

**Skipping the integrated pass.** Per-worker tests cannot detect every
cross-lane interaction. Rerun checks and review the combined diff after landing.

**Letting grok commit.** It is deny-ruled, but the deeper point is that the
commit message is a human-facing artifact subject to the text gate and to your
voice. Treat it as your work product.

**A fourth remediation cycle.** Three is the circuit breaker. A finding that
survives three cycles needs a decision from you or the user.

**Delegating exploration.** grok in a fresh worktree with no repo context is the
worst possible agent for "figure out why this is slow." Explore in your own
session, then delegate the change you identified.
