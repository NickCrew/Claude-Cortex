---
name: agent-loops
description: Complete operational workflow for implementer agents (Codex, Gemini, etc.) making code changes and writing tests. Drives all work through atomic commits, with each loop operating on the smallest complete, reviewable change. Defines the Code Change Loop, Test Writing Loop, Lint Gate, required text self-review, and deferred finding tracking process with circuit breakers, severity levels, and escalation rules. Includes an opt-in Fast-Track Mode that tightens the circuit breakers and drops the escalation pause for speed. Requires `git atomic commit` for all commits. Includes bundled provider-aware review scripts that keep same-model shell-outs as the last resort, plus a fresh-context Codex fallback for code review and test audit. Use this skill when starting any implementation task.
keywords:
  - agent loops
  - agent workflow
  - atomic commit
  - atomic commits
  - circuit breaker
  - code change task
  - code quality
  - code review loop
  - deferred findings
  - deferred fixes
  - DEFERRED.md
  - fast-track mode
  - fast-track review
  - non-blocking circuit breaker
  - filing issues from review findings
  - implementation loop
  - implementer
  - independent review
  - lint gate
  - linter
  - remediation
  - remediation cycle
  - session wrap-up
  - specialist review
  - starting implementation work
  - test writing loop
  - text self-review
  - documentation self-review
  - commit message self-review
  - writing tests after implementation
file_patterns:
  - '**/*.go'
  - '**/*.java'
  - '**/*.js'
  - '**/*.jsx'
  - '**/*.kt'
  - '**/*.py'
  - '**/*.rs'
  - '**/*.swift'
  - '**/*.ts'
  - '**/*.tsx'
confidence: 0.74
---

# Agent Workflow Loops

This skill defines the operational loops that implementer agents follow when making
code changes and writing tests. Each loop has explicit entry criteria, exit criteria,
and escalation rules. If you are an agent, follow these loops exactly.

**You do not review your own work.** All reviews are performed by an independent
reviewer. Prefer Claude via the bundled scripts. If Claude is unavailable, use a
different model before asking your own model family to review. Same-model shell-outs
are the last resort. You never grade your own homework.

The **Fast Text Self-Review Gate** is the sole exception. It is a mechanical cleanup
pass for human-facing text, not a semantic review of implementation or tests. Run it
yourself, then keep the independent code review and test audit unchanged.

**Bundled references:**
- `references/testing-standards.md` — Test quality standards (how to write tests)
- `references/audit-workflow.md` — Test gap discovery (how to find what's missing)
- `references/perspective-catalog.md` — Review perspective selection (used by primary and fallback code review)
- `references/review-prompt.md` — Code review prompt template for fallback reviewers
- `references/audit-prompt.md` — Test audit prompt template for module-scope (full-contract) audits
- `references/diff-audit-prompt.md` — Test audit prompt template for diff-scope (per-commit) audits; used by `diff-test-audit.sh` when `--git` is active
- `references/text-self-review.md`: Required fast scan for documentation, other human-facing text, and commit messages

**Bundled scripts:**
- `$SKILL_DIR/scripts/specialist-review.sh` — Provider-aware Claude/Gemini/Codex CLI path for code review
- `$SKILL_DIR/scripts/diff-test-audit.sh` — Provider-aware Claude/Gemini/Codex CLI path for test audit

### Locate Scripts

The bundled scripts live inside the installed skill directory, not the project tree.
Before invoking any script, resolve `SKILL_DIR` so paths work regardless of install scope:

```bash
SKILL_DIR="$(ls -d ~/.codex/skills/agent-loops 2>/dev/null || ls -d .codex/skills/agent-loops 2>/dev/null)"
```

All script invocations below use `"$SKILL_DIR/scripts/..."`. Run the snippet above once
at the start of your session and reuse the variable.

---

## Architecture: Who Does What

| Role | Agent | How |
|------|-------|-----|
| **Implementer** | Codex or Gemini | Writes code changes and test code |
| **Code Reviewer** | Claude preferred; non-self scripted fallback next; same-model provider last; fresh-context Codex final fallback | `specialist-review` keeps same-model shell-outs last; fallback reviewer uses bundled prompts and produces a review artifact |
| **Test Auditor** | Claude preferred; non-self scripted fallback next; same-model provider last; fresh-context Codex final fallback | `diff-test-audit` keeps same-model shell-outs last; fallback auditor uses bundled prompts and produces an audit artifact |
| **Remediator** | Codex or Gemini | Fixes findings from the independent review/audit artifact |

**Critical rule:** Codex and Gemini NEVER self-review unless every independent
provider path has already failed. Every review step must be performed by an
independent reviewer using this selection order:
1. Bundled script with automatic Claude-first, self-last provider selection
2. A fresh-context Codex reviewer that did not implement the change

If neither path is available, stop and escalate to the user.

## Why Shell-Based Review (Even for Claude)

The bundled scripts aren't a Codex/Gemini accommodation — they exist to enable
**cross-model independent review**, which every agent benefits from. The
provider rotation explicitly keeps the current agent's own model family last,
so a Claude agent invoking `specialist-review.sh` gets its review from Gemini
or Codex first, not another Claude instance.

Two kinds of reviewer independence are in play:

- **Cross-model independence** (shell scripts): reviewer is a *different model
  family* with different training data and alignment. Catches blind spots
  inherent to the current model. Requires shelling out to a different provider.
- **Fresh-context independence** (sub-agents): reviewer is the *same model
  family* but with no prior context. Catches local anchoring bias. Cheap to
  obtain via Task-tool sub-agents in Claude Code.

Agent-loops uses the first mechanism as its baseline because cross-model is a
stronger guarantee than fresh-context alone. Claude-native sub-agent flows
(like `multi-specialist-review`) add within-model multi-perspective diversity
on top of the shell-based baseline when warranted — they don't replace it.

## Reviewer Selection Order

When a review or audit is required, use this exact fallback chain:

1. **Bundled script first.** Let the bundled script try Claude, then another model
   family, and keep the current model family last. The script validates the artifact
   contract before accepting the generated artifact.
2. **Fresh-context Codex next.** Spawn a reviewer agent with fresh context. That
   agent must:
   - not have authored or edited the implementation under review
   - receive only the task spec, relevant diff/module/tests, and the bundled references
   - act only as reviewer/auditor, not as implementer
   - write its result to a markdown artifact under `.cortex/reviews/`
3. **Escalate** if no independent reviewer is available.

Treat fallback artifacts exactly like script-generated `REVIEW_FILE` or
`REPORT_FILE` outputs in the loops below. Call out fallback usage in the handoff so
humans know whether the review came from Claude, Gemini, Codex, or fresh-context Codex.

---

## Fast Text Self-Review Gate

Read `references/text-self-review.md` before the first text gate in a session. Apply
the gate to every human-facing text artifact you add or edit, including:

- READMEs, documentation, tutorials, guides, changelogs, and release notes
- PR, issue, and task text written as part of the implementation
- User-facing UI copy, help text, error messages, docstrings, and prose comments
- The commit subject and body
- The final handoff

Exclude generated or vendored text, exact quotations, commands, identifiers, and test
fixture strings that are not intended as prose. Existing lines you did not edit are
also out of scope.

Run the gate after drafting and immediately before each commit or final handoff:

1. Scan every added or edited in-scope line against the bundled reference.
2. Treat every in-scope match or structural pattern as a finding.
3. Fix every finding. Do not downgrade, defer, waive, or record it in issue tracking.
4. Re-scan the revised text until no findings remain.
5. For a commit, scan the message after drafting it. If the wording changes, scan it
   again before running `git atomic commit`.

A clean text gate is required even when the test audit is skipped as trivial. Do not
mention the scan in the commit message. Describe only the substantive change.

---

## Skill Invocation Reference

### Pre-Review: Impact Analysis with Codanna (Optional)

Before requesting code review, you can use codanna to understand the blast radius
of your changes. This provides grounded structural data that helps scope the review
and catch issues the diff alone won't reveal.

```bash
# What calls the functions you changed?
codanna mcp find_callers process_request --watch

# What's the full impact if this symbol changes?
codanna mcp analyze_impact DatabaseConnection --watch --json

# Feed impact data into review context
IMPACT=$(codanna mcp analyze_impact "$CHANGED_SYMBOL" --watch --json 2>/dev/null)
```

This is optional — agent-loops works without codanna. But when available, impact data
makes reviews more precise and catches downstream breakage the diff doesn't show.

### `specialist-review` — Request Code Review

**When:** After completing implementation, after each remediation cycle.
**What you get back:** Findings with severity levels (P0-P3) and a verdict (BLOCKED / PASS WITH ISSUES / CLEAN).

#### IMPORTANT: Source Files Only

Scope `specialist-review` to **source files only**. Do NOT include test files
(`*.test.*`, `*.spec.*`, `__tests__/`) in the path filter — tests are reviewed
separately in **Loop 2** via `diff-test-audit`.

Source reviewers must not publish test-coverage findings. They must also exclude
pre-existing defects unless the reviewed change activates the defect, makes it
reachable, or materially worsens it.

#### IMPORTANT: Blocking Findings Need Concrete Evidence

Every P0/P1 must cite a concrete failing path, identified consumer, violated
contract, or reproducible test. A hypothetical downstream risk with no identified
consumer is P2 at most. Before publishing any P0/P1, the reviewer must try to
falsify it against the scoped diff, complete current files, and prior disposition.

#### IMPORTANT: Do Not Review the Code Yourself

Your ONLY job is to invoke an independent reviewer and read the output artifact. Do
NOT analyze the diff as the reviewer. Do NOT write review comments yourself. Do NOT
adopt perspectives yourself. Route the review to Claude first, then fallback if needed.

Claude is still the preferred reviewer because it can load domain-specific skills such as
`owasp-top-10`, `secure-coding-practices`, and `python-testing-patterns`. The bundled
script now tries Claude first, then a different model family, and keeps same-model
shell-outs for last resort. Codex and Gemini are both available as explicit providers.
If the automated providers are unavailable or fail, continue with a fresh-context Codex
reviewer instead of reviewing the code yourself.

#### Automated Path: Provider-Aware Script

> **LONG-RUNNING CALL — USE THE POLLING PATTERN BELOW.**
> This script invokes an external LLM and takes **3-5 minutes for larger diffs**.
> Do NOT start remediation, tests, or commits while the review is in progress.
> When calling from a Bash tool, set `timeout: 600000` (10 min) — the default
> 120-second timeout will kill the subprocess before the reviewer finishes.
> The review is only done when you have a `REVIEW_FILE` path in hand.

**Polling invocation (REQUIRED)** — run the review in the background and poll
so the Bash tool receives periodic output and does not time out:

```bash
# Start review in background, capture stdout (the result file path) separately
REVIEW_TMP=$(mktemp /tmp/review-out.XXXXXX)
"$SKILL_DIR/scripts/specialist-review.sh" --git -- src/parser/ src/auth.rs \
  >"$REVIEW_TMP" &
REVIEW_PID=$!

# Poll every 15s — each echo keeps the Bash tool connection alive
while kill -0 "$REVIEW_PID" 2>/dev/null; do
  sleep 15
  echo "[poll] Review still running (pid $REVIEW_PID)..."
done

# Collect exit code and read result
wait "$REVIEW_PID"
REVIEW_EXIT=$?
if [[ $REVIEW_EXIT -eq 0 ]]; then
  REVIEW_FILE=$(cat "$REVIEW_TMP")
  echo "Review complete: $REVIEW_FILE"
  cat "$REVIEW_FILE"
else
  echo "Review failed (exit $REVIEW_EXIT):"
  cat "$REVIEW_TMP"   # contains failure summary with stderr paths and debug info
fi
rm -f "$REVIEW_TMP"
```

The script emits heartbeat lines to stderr every 15 seconds during provider
execution. Combined with the poll loop above, this ensures continuous output.

Additional invocation forms (wrap any of these in the polling pattern above):

```bash
# Review changes since a specific ref, scoped to a directory
"$SKILL_DIR/scripts/specialist-review.sh" --git origin/main -- claude_ctx_py/

# Review all changes vs last commit (use sparingly in monorepos)
"$SKILL_DIR/scripts/specialist-review.sh" --git

# Pipe in a pre-filtered diff
git diff HEAD~3..HEAD -- src/ | "$SKILL_DIR/scripts/specialist-review.sh" -

# Review a diff file
"$SKILL_DIR/scripts/specialist-review.sh" /path/to/changes.diff

# Custom output directory
"$SKILL_DIR/scripts/specialist-review.sh" --git --output ./my-reviews -- src/

# Force a specific provider
"$SKILL_DIR/scripts/specialist-review.sh" --provider gemini --git -- src/parser/
"$SKILL_DIR/scripts/specialist-review.sh" --provider codex --git -- src/parser/
```

**Always scope to the files you touched.** In a monorepo, an unscoped `--git` sends
the entire repo diff to the reviewer, wasting tokens and risking timeouts.

Provider selection:

- Default is `auto`, which tries Claude first and keeps the current agent's own
  model family last.
- Override per run with `--provider auto|claude|codex`.
- **Gemini is deprecated.** `auto` never selects it, and a deprecated provider is
  not resurrected as the self-provider last resort. `--provider gemini` still runs
  and warns, so existing invocations keep working while they are migrated. Treat
  Codex as the non-Claude reviewer.
- Override by environment with `AGENT_LOOPS_LLM_PROVIDER` or `SPECIALIST_REVIEW_PROVIDER`.
- Claude defaults to the current `sonnet` alias, and Codex defaults to
  `gpt-5.6-sol`. Override provider models with `CLAUDE_MODEL`, `GEMINI_MODEL`,
  or `CODEX_MODEL`.
- Claude reviewers run with `--safe-mode` and no built-in tools. The prompts
  already forbid tool use and inline every file the reviewer needs, so the tool
  schemas and the CLAUDE.md/hooks/plugin payload were pure cold-start overhead
  (45,390 fixed input tokens per invocation before, 5,691 after; measured
  2026-09-15). Set `AGENT_LOOPS_CLAUDE_SAFE_MODE=0` to restore repo context, or
  `AGENT_LOOPS_CLAUDE_TOOLS=Read,Grep` to give the reviewer lookup. `--bare`
  replaces `--safe-mode` when `ANTHROPIC_API_KEY` is set.
- Set `CLAUDE_EFFORT=low|medium|high|xhigh|max` or
  `CODEX_EFFORT=none|low|medium|high|xhigh|max` to control reviewer effort.
  Leave the variable unset to use the provider default.
- For each atomic change, recommend `xhigh` for its first independent review or
  audit invocation only. Set the effort variable for every configurable primary
  provider that might be selected automatically, for example:
  ```bash
  CLAUDE_EFFORT=xhigh CODEX_EFFORT=xhigh \
    "$SKILL_DIR/scripts/specialist-review.sh" --git -- src/parser/
  ```
- After that first invocation, stop using `xhigh` for every later review and audit
  cycle associated with the same atomic change. Leave the effort variables unset
  to use provider defaults, or set them to `high` when the remaining scope still
  warrants additional reasoning. Do not carry an `xhigh` export into remediation
  reviews or re-audits.
- Enable a second reviewer with `AGENT_LOOPS_SECONDARY_PROVIDER=claude|gemini|codex`
  and optionally `AGENT_LOOPS_SECONDARY_MODEL=<model>` and
  `AGENT_LOOPS_SECONDARY_EFFORT=<effort>`. Use
  `SPECIALIST_REVIEW_SECONDARY_PROVIDER` / `SPECIALIST_REVIEW_SECONDARY_MODEL`
  / `SPECIALIST_REVIEW_SECONDARY_EFFORT` for code-review only, or
  `TEST_REVIEW_SECONDARY_PROVIDER` / `TEST_REVIEW_SECONDARY_MODEL` /
  `TEST_REVIEW_SECONDARY_EFFORT` for test-audit only. The script preserves
  both raw artifacts and emits one synthesized final artifact.
- To conserve Claude usage while keeping a second signal, use:
  `CLAUDE_MODEL=sonnet AGENT_LOOPS_SECONDARY_PROVIDER=codex` or
  `CLAUDE_MODEL=sonnet AGENT_LOOPS_SECONDARY_PROVIDER=gemini`.
- Set `AGENT_LOOPS_SELF_PROVIDER=claude|gemini|codex` when the current agent is not
  auto-detected. Codex, Gemini, and Claude sessions auto-detect themselves when
  their standard session markers are present.
- The script validates the review artifact shape before accepting it; invalid provider output is rejected and the next fallback is tried.
- If both CLIs are unavailable or fail, use the fresh-context Codex fallback below.

#### Usage Metrics

Every provider invocation appends a row to a durable ledger outside the repository,
so the record survives `.agents/reviews` cleanup and spans every repo the skill
runs in. Rows carry tokens, cost, wall time, severity counts, verdict, and cycle.

- Ledger: `~/.local/state/agent-loops/usage.jsonl`, overridable with
  `AGENT_LOOPS_STATE_DIR` or `XDG_STATE_HOME`. `AGENT_LOOPS_METRICS=0` disables
  recording.
- Export `AGENT_LOOPS_SESSION=<session-key>` once per agent session, reusing the
  same key as the `DEFERRED.md` session section so usage and deferred findings
  line up. Rows without it land under `(unkeyed)`.
- Export `AGENT_LOOPS_TASK=<task-id>` and `AGENT_LOOPS_TASK_CLASS=<class>` before
  running a loop. Every row the scripts write then carries them, with no change
  to how the scripts are called. Without a task id, two unrelated pieces of work
  reviewed in one session merge into a single blob and per-task cost means
  nothing. Use a stable id: a ticket key, a branch name, a short slug.
- Task class is a free-form label, so pick a small vocabulary and keep it
  steady. `refactor`, `bugfix`, `migration`, `feature`, `test-backfill`, and
  `docs` are enough to start. The class is what later answers which work is safe
  to hand to a cheaper model, so an inconsistent vocabulary costs more than a
  coarse one.
- Query with `scripts/loop-metrics.py`:
  ```bash
  loop-metrics.py summary                 # totals for this session
  loop-metrics.py report                  # cost per verified success by class
  loop-metrics.py report --by model       # ... by model
  loop-metrics.py tasks                   # one row per task, with its outcome
  loop-metrics.py list                    # turn-by-turn drill-down
  loop-metrics.py list --all --since 7d   # recent history across sessions
  loop-metrics.py sessions                # every recorded session
  loop-metrics.py summary --json          # machine-readable
  ```
  Filters: `--session`, `--repo`, `--branch`, `--provider`, `--loop`, `--task`,
  `--kind`, `--since`, `--last`, `--all`.
- When a loop ends, record what only the agent knows. `--outcome` is required,
  because a task with no recorded outcome cannot be counted as a success or as a
  failure, and the ledger is worth little without it:
  ```bash
  loop-metrics.py close --loop code-review --task CRM-36475 --cycles 2 \
    --outcome accepted --human guidance --disagreements 2 --deferred-p2 3
  ```
  - `--outcome accepted` means review passed and the work was kept. This is the
    only value that counts as a verified success. `rejected` means review never
    passed. `abandoned` means the loop was dropped before any verdict.
  - `--human` records how far a human had to step in: `none` (unattended),
    `guidance` (a hint or a correction), `rescue` (the human fixed what the loop
    could not), `takeover` (the human finished the work). Defaults to `none`, so
    record it honestly rather than by omission.
  - `--disagreements N` counts the solo findings that survived triage: findings
    only one reviewer raised that turned out to be real. The synthesizer already
    records how far the two reviewers diverged; this records how much of that
    divergence was worth paying for, which only the agent knows. Record it
    whenever a secondary provider ran.
  - `--breaker-fired --breaker-reason "<reason>"` whenever the circuit breaker
    tripped. The reason is free text and is worth writing precisely: a breaker
    that fires on the same recurring finding says something different about a
    model than one that fires on a spent turn budget.
- Costs are a floor, not an exact figure: Claude reports `total_cost_usd`, Codex
  reports tokens only. A summary covering a provider that reports no cost prints
  `$X.XX+`.
- When a secondary provider runs, the synthesized artifact carries a
  `### Reviewer Agreement` section comparing the two reviews finding by finding,
  and the ledger reads those numbers back automatically. `report` shows them as
  `solo%`, how far the two reviewers diverged, against `confirmed`, how much of
  that divergence survived triage. A second model that diverges constantly but is
  never confirmed is generating noise; one that diverges rarely and is confirmed
  every time is catching what the first missed.
  - The comparison matches on file, then line proximity and title similarity. It
    is a heuristic over free text, deliberately tuned to under-merge, so `agreed`
    is a floor and the solo counts are a ceiling. Treat a solo finding as real
    only after triaging it.
  - Because the comparison deduplicates, the synthesized `### Summary` counts
    unique findings. A defect both reviewers raised is counted once, at the
    higher of the two severities, rather than twice.
- `report` charges every task's spend, including retries, redone cycles, and
  tasks that never passed, against the tasks that did pass. Cost per verified
  success is therefore total spend over accepted tasks, not the average cost of
  the runs that happened to work. A model that has to be rerun is not cheap, and
  this is the denominator that shows it. When nothing has been accepted yet, the
  report says the figure is not computable rather than printing a zero.

#### Manual Fallback: Fresh-Context Codex

If the bundled script cannot get a usable artifact from any scripted provider:

1. Generate the same scoped diff you would have sent to the script.
2. Provide the reviewer:
   - `references/review-prompt.md`
   - `references/perspective-catalog.md`
   - the scoped diff
   - the complete current contents of every scoped file
   - the prior review artifact, if this is a remediation cycle
3. Require the reviewer to emit markdown that follows the `Review Output Format`
   documented later in this skill.
4. Save that output under `.cortex/reviews/review-<timestamp>-fallback.md` and treat
   the saved path as `REVIEW_FILE`.

#### Size Guards and `--jumbo`

Both `specialist-review.sh` and `diff-test-audit.sh` enforce a **soft
size guard** before sending content to the reviewer:

| Script                   | Default limit          | Env override                          |
|--------------------------|------------------------|---------------------------------------|
| `specialist-review.sh`   | 3000 diff lines        | `AGENT_LOOPS_MAX_DIFF_LINES`          |
| `diff-test-audit.sh` | 500 KB source + tests  | `AGENT_LOOPS_MAX_CONTENT_BYTES`       |

The guard behaves as a two-step decision gate, not a hard cap:

1. **First run aborts on oversize.** The abort is deliberate: it forces you
   to consider whether the change can be split before sending a large
   payload to the reviewer. The error message lists concrete split
   strategies (by path filter, by ref range, by sub-module, by logical
   scope). Try those first.

2. **If splitting doesn't make sense, rerun with `--jumbo`.** Use this flag
   when the change is genuinely cohesive and decomposing it would fragment
   a single logical unit — a refactor that only reads correctly as a whole,
   generated code, or a single-commit feature whose parts don't stand alone.
   `--jumbo` sends the full content to the reviewer (no truncation).

   ```bash
   # First run aborts with splitting guidance
   "$SKILL_DIR/scripts/specialist-review.sh" --git -- src/big-refactor/

   # After deciding the change can't be split, retry with --jumbo
   "$SKILL_DIR/scripts/specialist-review.sh" --jumbo --git -- src/big-refactor/
   ```

`--jumbo` is a considered override, not a default. Use it only after the
abort made you think about splitting. Modern provider context windows
(Claude Opus/Sonnet 4.x, Gemini 2.5 Pro, GPT-5.6 Sol) can absorb the full
payload, but reviewers do their best work on focused diffs — so prefer
splitting when it's natural, and reach for `--jumbo` when it isn't.

`AGENT_LOOPS_ALLOW_TRUNCATION=1` still exists for backward compatibility
but silently truncates, which produces partial reviews. Prefer `--jumbo`
over truncation in nearly every case.

#### Anti-Patterns

- **Performing the review yourself** — Use an independent reviewer, never the implementer.
- **Summarizing the diff before invoking the script** — Unnecessary. The script reads the diff directly.
- **Ignoring the output artifact** — The review is written to a file. Read it.
- **Using a same-context Codex agent as reviewer** — If Codex is the fallback reviewer, it must have fresh context and no implementation authorship.
- **Stopping at the first Claude failure** — Let the script try the non-self provider before the same-model last resort and fresh-context Codex.
- **Skipping the polling pattern** — Use the polling invocation from the section above. The review takes 3-5 minutes; without the poll loop the Bash tool will time out or the agent will lose track of the process. Set `timeout: 600000` on the Bash call.
- **Moving on before you have `REVIEW_FILE`** — The review is a gate. Do not proceed to findings triage, remediation, tests, or commit until the poll loop exits and you have a file path.
- **Reaching for `--jumbo` before considering a split** — The first-run abort is a forcing function. Use `--jumbo` only after you've decided the change is cohesive; don't paper over a legitimately splittable diff.

### `diff-test-audit` — Request Test Audit

**When:** Per-commit test coverage check — verifies the files your diff touched have adequate tests.
**What you get back:** A gap report covering both missing coverage AND test quality issues (mirror tests, flaky assertions, etc.) scoped to your changed files, with P0/P1/P2 severity.

#### Scope: Default to Diff, Not Module

This audit is a per-commit completeness check — did your change get tested — not
a module-level survey. Default to scoping by files the diff touched (`--git`
filters the audit to changed files; add `-- <paths>` to narrow further):

```bash
"$SKILL_DIR/scripts/diff-test-audit.sh" <module> --git
"$SKILL_DIR/scripts/diff-test-audit.sh" <module> --git -- <touched-files>
```

When `--git` is active, the script uses a **diff-focused prompt**
(`references/diff-audit-prompt.md`) that explicitly scopes findings to
behaviors introduced or modified by the diff. Pre-existing untested code in
touched files is **out of scope** — those gaps are not reported. This
prevents the "audit surfaces noise in neighboring code" problem a
full-contract prompt would produce even at file scope.

For full module audits (mapping a module's public contract and surveying
coverage across unmodified code), use the **`test-review` skill** instead. It
uses parallel Haiku sub-agents with synthesis — better suited to exhaustive
module work. The full-contract prompt (`audit-prompt.md`) is still used by
this script when invoked without `--git`, but that path is legacy — module
audits belong in `test-review`.

#### IMPORTANT: Do Not Audit the Tests Yourself

Your ONLY job is to invoke an independent auditor and read the output artifact. Do
NOT map behaviors yourself. Do NOT classify test coverage yourself. Do NOT produce
the gap report yourself. Route the audit to Claude first, then fallback if needed.

Claude is still the preferred auditor because it can apply the testing standards and audit
workflow with project-aware skill support. The bundled script now tries Claude first,
then a different model family, and keeps same-model shell-outs for last resort. Codex
and Gemini are both available as explicit providers. If the automated providers are
unavailable or fail, continue with a fresh-context Codex auditor instead of skipping
the audit.

#### Automated Path: Provider-Aware Script

> **LONG-RUNNING CALL — USE THE POLLING PATTERN BELOW.**
> This script invokes an external LLM and takes **3-5 minutes for larger modules**.
> Do NOT start writing tests or commits while the audit is in progress.
> When calling from a Bash tool, set `timeout: 600000` (10 min) — the default
> 120-second timeout will kill the subprocess before the auditor finishes.
> The audit is only done when you have a `REPORT_FILE` path in hand.

**Polling invocation (REQUIRED)** — run the audit in the background and poll
so the Bash tool receives periodic output and does not time out:

```bash
# Start audit in background, capture stdout (the result file path) separately
# Default scope: --git filters to files the current diff touched
REPORT_TMP=$(mktemp /tmp/audit-out.XXXXXX)
"$SKILL_DIR/scripts/diff-test-audit.sh" /path/to/module --git \
  >"$REPORT_TMP" &
AUDIT_PID=$!

# Poll every 15s — each echo keeps the Bash tool connection alive
while kill -0 "$AUDIT_PID" 2>/dev/null; do
  sleep 15
  echo "[poll] Audit still running (pid $AUDIT_PID)..."
done

# Collect exit code and read result
wait "$AUDIT_PID"
AUDIT_EXIT=$?
if [[ $AUDIT_EXIT -eq 0 ]]; then
  REPORT_FILE=$(cat "$REPORT_TMP")
  echo "Audit complete: $REPORT_FILE"
  cat "$REPORT_FILE"
else
  echo "Audit failed (exit $AUDIT_EXIT):"
  cat "$REPORT_TMP"   # contains failure summary with stderr paths and debug info
fi
rm -f "$REPORT_TMP"
```

The script emits heartbeat lines to stderr every 15 seconds during provider
execution. Combined with the poll loop above, this ensures continuous output.

Additional invocation forms (wrap any of these in the polling pattern above).
All default to diff scope via `--git`; for full module audits use the
`test-review` skill, not this one.

```bash
# Default: audit changed files since main
"$SKILL_DIR/scripts/diff-test-audit.sh" /path/to/module --git

# Narrow further with explicit file filter
"$SKILL_DIR/scripts/diff-test-audit.sh" /path/to/module --git -- src/parser/ src/auth.py

# Audit changed files since a specific ref
"$SKILL_DIR/scripts/diff-test-audit.sh" /path/to/module --git origin/main

# Quick review of specific test files only
"$SKILL_DIR/scripts/diff-test-audit.sh" --quick /path/to/test_file.py

# Force a specific provider (still diff-scoped via --git)
"$SKILL_DIR/scripts/diff-test-audit.sh" --provider gemini /path/to/module --git
"$SKILL_DIR/scripts/diff-test-audit.sh" --provider codex /path/to/module --git
```

Provider selection:

- Default is `auto`, which tries Claude first and keeps the current agent's own
  model family last.
- Override per run with `--provider auto|claude|codex`.
- **Gemini is deprecated.** `auto` never selects it, and a deprecated provider is
  not resurrected as the self-provider last resort. `--provider gemini` still runs
  and warns, so existing invocations keep working while they are migrated. Treat
  Codex as the non-Claude reviewer.
- Override by environment with `AGENT_LOOPS_LLM_PROVIDER` or `TEST_REVIEW_PROVIDER`.
- Follow the per-atomic-change effort rule above. If the initial code review already
  used `xhigh`, use the provider default or `high` for every audit and re-audit.
- Set `AGENT_LOOPS_SELF_PROVIDER=claude|gemini|codex` when the current agent is not
  auto-detected. Codex sessions auto-detect themselves already.
- The script validates the audit artifact shape before accepting it; invalid provider output is rejected and the next fallback is tried.
- If both CLIs are unavailable or fail, use the fresh-context Codex fallback below.

#### Manual Fallback: Fresh-Context Codex

If the bundled script cannot get a usable artifact from any scripted provider:

1. Gather the same source, tests, and bundled references the script would have used.
2. Provide the auditor:
   - `references/audit-prompt.md`
   - `references/testing-standards.md`
   - `references/audit-workflow.md`
   - the scoped module and test content
3. Require the auditor to emit markdown that follows the same gap-report contract
   used by this skill's audit loop.
4. Save that output under `.cortex/reviews/test-audit-<timestamp>-fallback.md` and
   treat the saved path as `REPORT_FILE`.

Act on findings:
- **P0 (Security/Correctness Critical)**: Fix before merge.
- **P1 (Reliability/Edge Cases)**: Fix in current sprint.
- **P2 (Completeness/Confidence)**: Follow the Loop 4 task-management policy when
  deferred.

#### Size Guards and `--jumbo`

`diff-test-audit.sh` enforces the same two-step size guard as
`specialist-review.sh` (limit: 500 KB of source + tests combined). On the
first oversized run the script aborts with splitting suggestions; pass
`--jumbo` on retry if the module is cohesive and cannot be decomposed.
See the full explanation under *specialist-review → Size Guards and
`--jumbo`* above — the decision framework is identical.

```bash
# First run aborts when source+tests exceed 500 KB
"$SKILL_DIR/scripts/diff-test-audit.sh" /path/to/big/module

# After deciding the module can't be split, retry with --jumbo
"$SKILL_DIR/scripts/diff-test-audit.sh" --jumbo /path/to/big/module
```

#### Anti-Patterns

- **Performing the audit yourself** — Use an independent auditor, never the implementer.
- **Pre-reading source before invoking the script** — Unnecessary. The script passes the module path to the provider flow.
- **Ignoring the output artifact** — The gap report is written to a file. Read it.
- **Using a same-context Codex agent as auditor** — If Codex is the fallback auditor, it must have fresh context and no authorship of the tested change.
- **Proceeding without any audit artifact** — Let the script try the non-self provider before the same-model last resort and fresh-context Codex.
- **Skipping the polling pattern** — Use the polling invocation from the section above. The audit takes 3-5 minutes; without the poll loop the Bash tool will time out or the agent will lose track of the process. Set `timeout: 600000` on the Bash call.
- **Moving on before you have `REPORT_FILE`** — The audit is a gate. Do not proceed to gap analysis, test writing, or commit until the poll loop exits and you have a file path.
- **Reaching for `--jumbo` before considering a split** — The first-run abort is a forcing function. Use `--jumbo` only after you've decided the module is cohesive; don't paper over a legitimately splittable audit.

---

### Team Review: User-Triggered Only

Multi-specialist team review is **not an agent tool**. It is a user-triggered
operation — the cost profile (~$2-3 per review) and authority profile
(PR-level / security-sensitive changes) warrant explicit user invocation.

The orchestration lives in a dedicated skill: **`multi-specialist-review`**.
Implementers using this skill do not invoke it themselves.

#### When to flag for team review in your handoff

Recommend team review to the user when the change scope matches any of:

- PR-level changes (5+ modified files)
- Multi-commit ranges (`main..feature-branch`) rather than atomic commits
- Security-sensitive paths (auth, crypto, payments, input validation)
- Single-turn `specialist-review` flagged quality concerns you could not resolve

Your handoff should name which criterion triggered the recommendation, the
scope a team review should cover, and any findings from `specialist-review.sh`
that warrant a second look. Do not block on the user running team review —
continue with single-turn `specialist-review.sh` in the meantime.

See `skills/multi-specialist-review/SKILL.md` for the orchestration details
(Claude Code only — requires the team API).

---

## Atomic Commits: The Unit of Work

Every loop operates on **atomic commits**, not features. An atomic commit is the
smallest change that is complete, correct, and reviewable in isolation.

### What Makes a Commit Atomic

An atomic commit:
- **Does one thing.** One bug fix, one new behavior, one refactor — not all three.
- **Is self-consistent.** The codebase compiles, tests pass, and lint is clean at this commit. You could revert it without breaking other commits.
- **Is reviewable in isolation.** A reviewer can understand the intent and evaluate correctness without seeing what comes next.
- **Groups related files.** If adding a function requires updating a test and a type — that's one commit, not three.

An atomic commit is NOT:
- An entire feature with multiple independent components.
- A single file (if the logical change spans several files).
- "Everything I did today."

### How This Drives the Loops

For a multi-component feature, decompose into a sequence of atomic commits.
Each commit gets its own pass through the relevant loop:

```
Feature: "Add rate limiting to API"

  Commit 1: rate limiter data model       → Code Change Loop → commit
  Commit 2: rate limiter business logic    → Code Change Loop → commit
  Commit 3: integrate into request handler → Code Change Loop → commit
  Commit 4: tests for rate limiter         → Test Writing Loop → commit
  Commit 5: lint fixes                     → Lint Gate → commit
```

The question at every step is: **"What is my next atomic commit?"** — not
"How do I implement this feature?"

### Commit Rules

1. **Use `git atomic commit`, not `git commit`.** Unless you have explicit user
   approval to commit another way, always use `git atomic commit`. It stages files
   and commits atomically, preventing common mistakes (staging `.`, empty messages,
   committing directories). Use `git atomic patch` when you need to stage individual
   diff hunks instead of whole files.
   ```bash
   git atomic commit "fix(parser): reject CONNECT requests with missing port" src/parser.rs tests/test_parser.rs
   # For partial staging (previously: committer --patch):
   git atomic patch --diff changes.diff "fix(parser): reject CONNECT requests" src/parser.rs
   ```
2. **Dirty files are OK — use `git atomic patch`.** If a file you need to commit
   already has uncommitted changes from other work, use `git atomic patch` to commit
   only your hunks. You do **not** need to escalate unless your changes overlap with
   the already-modified lines. If they overlap, stop and coordinate with the user.
3. **Commit at the end of every loop.** Each loop exit (code change, test writing,
   lint gate) produces a commit. Do not batch multiple loop exits into one commit.
4. **Run existing tests before committing.** After implementation, after lint fixes,
   after any code change — verify the existing test suite passes. A commit that
   breaks existing tests is not atomic.
5. **Pass the text gate.** Scan all in-scope text in the commit and the proposed
   commit subject and body. Fix every finding and re-scan until
   clean before running `git atomic commit`.
6. **Commit messages follow Conventional Commits.** `<type>(scope): <summary>`.
   The summary should describe *what changed*, not *what you were asked to do*.

### When to Split

If you find yourself in any of these situations, you need to split:
- Your diff touches more than one module for unrelated reasons.
- You're fixing a bug AND adding a feature in the same change.
- The review would need to evaluate two independent design decisions.
- You can describe your change only with "and" — "adds X **and** changes Y."

---

## Overview

There are three primary loops. They run sequentially — code loop, then test loop, then lint gate.
The text gate runs before every commit produced by those loops.

```
┌─────────────────────────────────────────────────────────────────┐
│                        CODE CHANGE LOOP                         │
│  Implement → specialist-review → Remediate → specialist-review  │
│  Exit: all P0/P1 findings resolved                              │
│  Output: clean code + findings tracked for P2+                  │
├─────────────────────────────────────────────────────────────────┤
│                        TEST WRITING LOOP                        │
│  Audit → Write Tests → Verify → Re-audit → Remediate → ...    │
│  Exit: all P0/P1 gaps covered, no bad tests                    │
│  Output: tests passing + findings tracked for P2+               │
├─────────────────────────────────────────────────────────────────┤
│                        LINT GATE                                │
│  Discover Linter → Auto-fix → Check → Remediate → Re-check    │
│  Exit: zero errors, no new warnings                             │
│  Output: lint-clean code                                        │
└─────────────────────────────────────────────────────────────────┘
```

---

## Fast-Track Mode

Fast-track is a tightened, non-blocking variant of the Loop 1 and Loop 2 circuit
breakers, for when the user explicitly asks to fast-track a review, run without
stopping for approval, or otherwise prioritize speed over exhaustiveness. It trades
depth for speed on remediation cycles; everything the tightened breaker doesn't
resolve is still recorded per Loop 4, never silently dropped.

Trigger fast-track mode only on explicit request — phrasing like "fast-track this
review," "run without stopping for approval," or "tighten the circuit breaker." Do
not self-select it for a normal implementation task.

### Parameters

Parse `key=value` pairs from the request before doing anything else (e.g.
`fast-track model=opus codeturns=3 pmax=2`). Unrecognized keys are an error — report
them and stop rather than silently ignoring a typo. Any key omitted falls back to its
default below. State the resolved value of every parameter (default or override) in
one line before the first script invocation.

| Parameter | Default | Meaning |
|---|---|---|
| `model` | `sonnet` | Value for `CLAUDE_MODEL` on every `specialist-review.sh` and `diff-test-audit.sh` invocation. |
| `firstpasseffort` | `xhigh` | Value for `CLAUDE_EFFORT` on turn 1 of each track (code review, test audit). |
| `effort` | `medium` | Value for `CLAUDE_EFFORT` on every turn after the first, on both tracks — deliberately lighter than the skill's own `high` recommendation. |
| `codeturns` | `2` | Max `specialist-review.sh` cycles before the code-review circuit breaker fires (default loop max is 3). |
| `testturns` | `1` | Max `diff-test-audit.sh` cycles before the test-audit circuit breaker fires (default loop max is 3). |
| `pmax` | `1` | Fix threshold — remediate findings at this severity or more severe. Lower is more severe, so the default fixes P0 and P1 and defers the rest. `pmax=0` fixes only P0; `pmax=2` also fixes P2. |

### Repository overrides take precedence

Before using the defaults above, check the current repository's task-management
guidance for its own agent-loops model/effort policy — read `AGENTS.md` first if the
current agent reads it natively (e.g. Codex), otherwise `CLAUDE.md`. A repo-level rule
overrides `model` and `effort` only — it does not override `codeturns`, `testturns`,
or `pmax`, which are fast-track-specific and have no repo-level equivalent. State
which value you used (the default or the override) before the first script
invocation.

### What Changes From the Default Loops

Fast-track keeps every step of Loop 1 and Loop 2 — `specialist-review` scoped to
source, `diff-test-audit` scoped to diff, remediation, tracking — it only changes the
turn budget and the breaker's failure behavior:

1. **Tightened turn budget.** `codeturns` (default 2) replaces Loop 1's 3-cycle
   circuit breaker; `testturns` (default 1) replaces Loop 2's 3-cycle circuit breaker.
2. **Non-blocking breaker.** The moment a track spends its turn budget with
   `pmax`-or-more-severe findings still open, stop that track immediately — do not
   attempt another cycle, and do not escalate to the user or pause for authorization.
   Move straight to the next track (code review to test audit) or to wrap-up.
3. **Breaker-cut findings still get recorded.** Every finding left open when the
   breaker fires gets a tracking entry per Loop 4, with `why` noted as "circuit
   breaker — turn budget spent, not evaluated as unfixable" so a later session knows
   it was deferred by budget, not judged unfixable.
4. **Fix policy unchanged in kind, parametrized in threshold.** Remediate only
   findings at `pmax` or more severe; do not fix, refactor, or touch anything less
   severe even if cheap — record it instead.
5. **Reporting.** One sentence per track: turns spent, findings fixed, findings
   deferred (split by below-`pmax` vs breaker-cut), and the `DEFERRED.md` session
   total, mirroring the Loop 4 turn-end reporting convention.

Everything else in this skill — atomic commits, source-only review scope,
diff-scoped audit, text gate, lint gate — applies unchanged in fast-track mode.

---

## Loop 1: Code Change Loop

### Severity Levels

| Severity | Meaning | Loop Behavior |
|----------|---------|---------------|
| P0 | Security flaw, incorrect behavior, data loss, crashes | MUST fix before exit |
| P1 | Error handling gaps, resource leaks, missing validation, concurrency issues | MUST fix before exit |
| P2 | Code quality, naming, documentation, minor edge cases | File issue, do not block |
| P3 | Style preferences, optional improvements, future optimization | File issue, do not block |

P0/P1 severity is evidence-gated. Each blocker must identify a concrete failing
path, consumer, violated contract, or reproducible test, and document the attempt
to falsify it. Risk without an identified consumer remains P2 until the consumer
is found.

### The Loop

```
ENTRY: Next atomic commit from your decomposition plan.
       (One logical change — see "Atomic Commits" above.)

┌──────────────────┐
│  IMPLEMENT       │ ← You (Codex/Gemini): write ONE atomic commit's worth of change
└──────┬───────────┘
       │
       ▼
┌──────────────────┐
│ specialist-review│ ← BLOCKING: run the script, wait for REVIEW_FILE, read it.
└──────┬───────────┘   Do NOT proceed until you have the artifact in hand.
       │                Scope to SOURCE files only — tests are reviewed in Loop 2.
       │
       ├── Findings? ──► Yes ──► Any P0 or P1? ──► Yes ──┐
       │                                                   │
       │                        No ──► File P2/P3 issues   │
       │                               Run tests ──► Pass? │
       │                               Commit (git atomic commit)  │
       │                               Exit loop           │
       │                                                   │
       │   No findings ──► Run tests ──► Pass?             │
       │                   Commit (git atomic commit)               │
       │                   Exit loop                        │
       │                                                   │
       ▼                                                   ▼
                                          ┌──────────────────┐
                                          │  REMEDIATE       │ ← You: fix ONLY P0/P1
                                          └──────┬───────────┘   findings cited by the review artifact
                                                 │
                                                 ▼
                                          ┌──────────────────┐
                                          │ specialist-review│ ← Run with --prior-review and only remediated files:
                                          └──────┬───────────┘   "$SKILL_DIR/scripts/specialist-review.sh" --git \
                                                 │                 --prior-review "$REVIEW_FILE" -- <remediated-files>
                                                 └── Loop back to findings check
```

### Deferred Findings Require Tracking

No loop closes with an unfixed finding unless there is a fixing commit, a tracking
record, or explicit user waiver. Specifically:

- **P0 / P1**: Do not close the loop. Fix it or escalate to the user for approval.
- **P2 / P3 in repositories with `.github/`**: Create a GitHub issue before
  committing and exiting the loop. Follow the repository's GitHub issue guidance.
- **P2 / P3 in repositories without `.github/`**: Append a compact entry to the
  agent-owned `DEFERRED.md` at the repository root before committing and exiting
  the loop. Never stage or commit this temporary log.

Do not silently carry deferred findings forward. The GitHub issue or `DEFERRED.md`
entry must exist before the loop exit commit. Follow the detailed routing, reporting,
wrap-up, and cleanup policy in Loop 4.

### Circuit Breaker

**Maximum iterations: 3 `specialist-review` cycles.**

If P0/P1 findings remain after 3 cycles:
1. Stop. Do not attempt a 4th remediation.
2. Produce a summary of unresolved findings with context on why they persist.
3. Escalate to human reviewer with the summary and the latest review artifact.

This prevents infinite loops when you keep introducing new issues while fixing old ones, or when a finding requires a design-level change you can't make in remediation scope.

In **Fast-Track Mode**, `codeturns` replaces the 3-cycle limit and step 3 above does
not apply — see Fast-Track Mode for the non-blocking breaker behavior.

### Code Review Checklist (Reviewer Criteria)

Any reviewer evaluates against these criteria. Use them to anticipate and prevent
issues before review, and to interpret findings during remediation.

**Correctness:**
- [ ] Does the code do what the spec says? Not more, not less.
- [ ] Are all error cases handled? No unwrap() on fallible operations in non-test code (Rust). No unhandled promise rejections (TS).
- [ ] Are numeric operations safe from overflow/underflow?
- [ ] Are string operations safe with unicode input?
- [ ] Does the code handle empty/zero/None inputs?

**Security (when applicable):**
- [ ] Is untrusted input validated before use?
- [ ] Are auth checks present on protected paths?
- [ ] Is sensitive data (keys, tokens) excluded from logs and error messages?
- [ ] Are timing-safe comparisons used for secrets?

**Patterns and conventions:**
- [ ] Does the code follow existing patterns in the codebase? (highest precedence)
- [ ] Are new types/functions placed in the right modules?
- [ ] Do public APIs have doc comments?
- [ ] Are error types specific and actionable?

**Resource management:**
- [ ] Are connections, file handles, and locks properly released?
- [ ] Are timeouts set on all I/O operations?
- [ ] Do caches/pools have bounded capacity?
- [ ] Is cleanup handled on error paths, not just success paths?

**Concurrency (when applicable):**
- [ ] Is shared state accessed through appropriate synchronization?
- [ ] Are lock scopes minimized?
- [ ] Could this deadlock? (nested locks, await while holding lock)

### Review Output Format (What the Reviewer Returns)

All review paths must produce this format. Parse it to determine your next action.

```markdown
## Code Review: [change description]

**Files reviewed:** [list]
**Iteration:** N of 3
**Model:** [provider/model]
**Effort:** [effort or provider default]
**Base commit:** [resolved commit]
**Head commit:** [resolved commit]
**Path filter:** [reviewed path scope]
**Finding dispositions:** [initial findings, or prior IDs marked fixed/still open/disputed]

### Findings

#### P0-001: [title]
**File:** `src/tunnel.rs:45-52`
**Issue:** [what's wrong]
**Impact:** [what happens if not fixed]
**Evidence:** [failing path, consumer, violated contract, or reproducible test]
**Falsification:** [attempt to disprove the finding and result]
**Suggested fix:** [specific guidance, not just "fix this"]

#### P1-001: [title]
**File:** `src/auth.rs:23`
**Issue:** [what's wrong]
**Impact:** [what happens if not fixed]
**Evidence:** [failing path, consumer, violated contract, or reproducible test]
**Falsification:** [attempt to disprove the finding and result]
**Suggested fix:** [specific guidance]

#### P2-001: [title]
**File:** `src/config.rs:100`
**Issue:** [what's wrong]
**Recommendation:** [what to improve]

### Summary
- P0: N findings (MUST fix)
- P1: N findings (MUST fix)
- P2: N findings (file issues)
- P3: N findings (file issues)
- **Verdict:** BLOCKED / PASS WITH ISSUES / CLEAN
```

### Remediation Rules

When fixing findings from the review artifact:
- Fix ONLY the cited findings. Do not refactor adjacent code.
- Do not introduce new functionality while remediating.
- If a fix requires changing the approach significantly, note this in the remediation and let the next reviewer evaluate the full new approach on the next review cycle.
- Each remediated finding should be annotated: `Fixed P0-001: [what was changed]`
- **Give remediation reviewers the full current context.** Scope the review to only
  the files you touched, but provide the complete current contents of those files,
  the scoped diff, and the previous artifact with every prior finding disposition.
  The bundled script assembles all three when you pass
  `--prior-review "$REVIEW_FILE"`; fallback reviewers must receive the same inputs:
  ```bash
  # Initial review — full scope
  REVIEW_FILE=$("$SKILL_DIR/scripts/specialist-review.sh" --git -- src/parser/ src/auth.rs)

  # Remediation review — only the files you fixed, with prior review for continuity
  REVIEW_FILE=$("$SKILL_DIR/scripts/specialist-review.sh" --git --prior-review "$REVIEW_FILE" -- src/auth.rs)
  ```
- If you disagree with a finding, see "Disagreeing with Review Findings" below — do not silently skip it.

---

## Loop 2: Test Writing Loop

This loop runs after the code change loop exits cleanly. It ensures the new (and existing) code has adequate test coverage.

The audit does double duty: it finds missing coverage AND flags bad tests (mirror tests, flaky assertions, etc.). A bad test doesn't close a gap, so a single audit pass catches both problems. No separate quality review step needed.

### Roles

| Role | Agent | Skill |
|------|-------|-------|
| **Auditor** | Claude preferred; non-self scripted fallback next; same-model provider last; fresh-context Codex final fallback | `diff-test-audit` keeps same-model shell-outs last; fallback auditor uses bundled references and writes an artifact |
| **Test Writer** | Codex or Gemini | Writes tests per `references/testing-standards.md` standards |

### Pragmatic Enforcement Policy

Use a hybrid gate to avoid unnecessary friction while preserving confidence:

- **Non-trivial code changes (default):** The test-writing loop is required. Do not close the loop without audit evidence from `diff-test-audit` or a fallback audit artifact, and a re-audit state with no unresolved P0/P1 gaps.
- **Trivial changes (explicit exception):** Docs-only, comments-only, formatting-only, or rename-only edits may skip the audit loop.
- **Text gate still required:** A trivial audit skip never skips the text self-review.
- **Mandatory note for skips:** Every skip must include `audit skipped: trivial` with a one-line reason in the loop summary.
- **Uncertainty rule:** If it is not clearly trivial, run the audit.

**Practical close criteria for implementer loops:**
1. Tests added or updated for the change (when behavior changed).
2. Local verification commands run and reported.
3. Audit evidence present, or explicit trivial skip note present.

### The Loop

```
ENTRY: Code change loop has exited cleanly.

┌──────────────────────┐
│  AUDIT               │ ← BLOCKING: run the script, wait for REPORT_FILE, read it.
└──────┬───────────────┘   Do NOT proceed until you have the artifact in hand.
       │                   Claude script first; fallback auditor uses the same scoped materials.
       ▼
┌──────────────────────┐
│  SCOPE APPROVAL      │ ← Human reviews gap report
└──────┬───────────────┘   P0/P1 auto-approved. P2+ at human discretion.
       │                   Approved gaps become your work list.
       ▼
┌──────────────────────┐
│  WRITE TESTS         │ ← You (Codex/Gemini): write tests for P0 first,
└──────┬───────────────┘   then P1. Follow testing-standards.md.
       │
       ▼
┌──────────────────────┐
│  VERIFY              │ ← You: run the tests locally. They must:
└──────┬───────────────┘   1. Compile / pass lint (test files — full lint in Loop 3)
       │                   2. All pass (no test is born failing)
       │                   3. Actually exercise the code (not no-ops)
       ▼
┌──────────────────────┐
│  RE-AUDIT            │ ← BLOCKING: run the script, wait for REPORT_FILE, read it.
└──────┬───────────────┘   Do NOT proceed until you have the artifact in hand.
       │                   Same module path — script re-reads source + tests.
       │                   Reviewer checks: gaps closed? new tests good?
       │
       ├── All P0/P1 resolved? ──► Yes ──► File P2/P3 issues
       │                                   Run full test suite
       │                                   Commit (git atomic commit)
       │                                   Exit loop ✅
       │
       └── No ──► Any P0/P1 remaining?
                  │
                  ▼
           ┌──────────────────┐
           │  REMEDIATE       │ ← You: fix/rewrite the flagged tests
           └──────┬───────────┘   or write tests for remaining gaps
                  │
                  └── Back to VERIFY
```

### What the Audit Catches

The audit report covers both gap analysis and quality in a single pass:

**Coverage gaps (missing tests):**
- Behaviors in the public contract with no corresponding test
- Error paths with no failure test
- Edge cases (empty input, boundary values, unicode) not exercised

**Test quality issues (bad tests):**
- Mirror tests — expected values computed from implementation, not hardcoded
- Trivial assertions — `assert(true)`, assertions that can never fail
- Happy-path-only — tested behavior has no edge case or failure test
- Over-mocking — mocks at internal boundaries, not just external (network, fs, time)
- Flaky patterns — timing-dependent assertions, hardcoded ports, shared state

A bad test shows up as an unclosed gap. A mirror test for behavior X means X is still "Missing" in the gap report, not "Covered". This is why one audit pass is sufficient.

### Audit Severity

| Severity | Meaning | Example |
|----------|---------|---------|
| P0 | Critical gap or false confidence | Missing auth test, mirror test on security path, assertion that passes with implementation deleted |
| P1 | Meaningful gap or fragile test | No error path test, happy-path-only, hardcoded port, timing-dependent assertion |
| P2 | Coverage improvement or test hygiene | Missing edge case, poor naming, verbose setup that should be a helper |

Every P0/P1 audit gap must cite a concrete behavior or consumer and a reproducible
test that would expose the gap. The auditor must first try to falsify the gap using
the complete source and existing tests. A hypothetical consumer that cannot be
identified limits the gap to P2.

Every accepted review and audit artifact records the actual model, effort, base and
head commits, path filter, and finding dispositions. These fields are execution
metadata, so the bundled scripts add them after provider output is accepted.

### Circuit Breaker

**Maximum iterations: 3 audit cycles** (initial audit + 2 re-audits).

If P0/P1 gaps remain after 3 cycles, escalate to human with a summary of what's proving difficult to test and why. This usually indicates the code needs refactoring to be testable — that's a design problem, not a test problem.

If Claude was unavailable for one or more audit cycles, include that fact in the
summary so humans know the audit path used.

In **Fast-Track Mode**, `testturns` replaces the 3-cycle limit and the escalation
above does not apply — see Fast-Track Mode for the non-blocking breaker behavior.

---

## Loop 3: Lint Gate

After the test writing loop exits cleanly, run the project linter against ALL files touched across both loops. Lint fixes are code changes: they may produce deferred findings or break tests, so the lint gate runs before deferred finding tracking.

### Linter Discovery

Discover the project's linter using this cascade. Stop at the first match:

1. **Project docs** — Check `CLAUDE.md`, `README.md`, and `CONTRIBUTING.md` for lint commands or conventions.
2. **Task runner targets** — Look for standard targets: `make lint`, `npm run lint`, `cargo clippy`, `./gradlew lint`, `bundle exec rubocop`, etc.
3. **Config file inference** — Match config files to linters:
   - `.eslintrc*` / `eslint.config.*` → `npx eslint`
   - `pyproject.toml [tool.ruff]` → `ruff check`
   - `pyproject.toml [tool.black]` → `black --check`
   - `.prettierrc*` → `npx prettier --check`
   - `Cargo.toml` → `cargo clippy`
   - `.rubocop.yml` → `bundle exec rubocop`
   - `.golangci.yml` → `golangci-lint run`
   - `biome.json` → `npx biome check`
4. **Fallback** — If no linter is discoverable, escalate to the user. **Never guess.**

### The Loop

```
ENTRY: Test writing loop has exited cleanly.

┌──────────────────────┐
│  DISCOVER LINTER     │ ← You: use the 4-step cascade above
└──────┬───────────────┘
       │
       ▼
┌──────────────────────┐
│  AUTO-FIX            │ ← You: run linter's auto-fix command (see table below)
└──────┬───────────────┘   Eliminates 80%+ of issues without iteration cost
       │
       ▼
┌──────────────────────┐
│  LINT CHECK          │ ← You: run lint check command
└──────┬───────────────┘
       │
       ├── Clean? ──► Yes ──► Run full test suite ──► Pass?
       │                      Commit (git atomic commit)
       │                      Exit loop ✅
       │
       └── No ──► Errors or new warnings remain
                  │
                  ▼
           ┌──────────────────┐
           │  REMEDIATE       │ ← You: manually fix remaining lint issues
           └──────┬───────────┘
                  │
                  ▼
           ┌──────────────────┐
           │  VERIFY TESTS    │ ← You: re-run tests to confirm lint fixes
           └──────┬───────────┘   didn't break anything
                  │
                  └── Back to LINT CHECK
```

### What "Clean" Means

- **Zero errors** from the project linter.
- **No new warnings** introduced by your changes.
- Pre-existing warnings in unmodified files are noted but not blocking.

### Auto-fix Reference

| Linter | Check Command | Auto-fix Command |
|--------|--------------|-----------------|
| ESLint | `npx eslint .` | `npx eslint . --fix` |
| Ruff | `ruff check .` | `ruff check . --fix` |
| Black | `black --check .` | `black .` |
| Prettier | `npx prettier --check .` | `npx prettier --write .` |
| Clippy | `cargo clippy` | `cargo clippy --fix --allow-dirty` |
| RuboCop | `bundle exec rubocop` | `bundle exec rubocop -A` |
| golangci-lint | `golangci-lint run` | `golangci-lint run --fix` |
| Biome | `npx biome check .` | `npx biome check . --fix` |
| rustfmt | `cargo fmt --check` | `cargo fmt` |
| gofmt | `gofmt -l .` | `gofmt -w .` |

### Auto-fix Rules

1. **Always auto-fix before manual remediation.** Auto-fix eliminates the mechanical majority.
2. **Re-run tests after auto-fix.** If auto-fix breaks tests, revert the auto-fix and remediate manually.
3. **Revert if auto-fix breaks tests.** A passing test suite takes priority over lint cleanliness.

### Circuit Breaker

**Maximum iterations: 2 lint-check cycles** (initial check + 1 re-check after remediation).

Lint is mechanical, not semantic. If you can't get clean in 2 cycles, the issue is either a misconfigured rule or a design problem:
1. Stop. Do not attempt a 3rd remediation.
2. Summarize unresolved lint errors with context on why they persist.
3. Escalate to human reviewer with the summary.

### Severity Model

Lint findings use a **binary pass/fail** model — no P0/P1/P2 triage. Lint rules are team policy: the agent complies, it doesn't judge. If a rule seems wrong, escalate to the user rather than disabling or ignoring it.

---

## Loop 4: Deferred Finding Verification and Session Wrap-Up

Verify that every deferred P2/P3 finding from all review and audit artifacts has
either a GitHub issue or a compact `DEFERRED.md` entry. Add any missing records
before closing the implementation loop.

### Repository Task-Management Routing

- If `.github/` exists at the repository root, use GitHub Issues. This is an
  explicit tracker-precedence rule: the `.github/` signal selects the tracker.
- Read the repository's task-management guidance, including applicable
  `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md`, `README.md`, and files under
  `.github/ISSUE_TEMPLATE/`. Follow compatible guidance for GitHub issue templates,
  labels, projects, milestones, grouping, and required content.
- Treat GitHub tooling as unavailable only when both conditions are true:
  1. No configured GitHub integration can create the issue.
  2. The `gh` command is absent or `gh auth status` fails.
- If a GitHub issue cannot be created, fix the finding, obtain an interactive user
  waiver, or stop the loop pending approval. Never create a local substitute for a
  GitHub issue.
- If `.github/` does not exist, use the session log policy below. Do not use
  `.cortex/fixes/` or any equivalent artifact directory.

### Non-GitHub Session Log

Use `<repository-root>/DEFERRED.md` as a temporary session log. Resolve the exact
repository root before writing. The log must start with this ownership sentinel:

```markdown
<!-- agent-loops-deferred-log:v1 -->
# Deferred Findings
```

Apply these ownership and safety rules:

- Create the file only when the first P2/P3 finding is deferred.
- Never stage or commit it.
- If `DEFERRED.md` exists without the exact sentinel, treat it as user-owned. Do
  not read it as an agent log, overwrite it, append to it, or delete it. Ask the
  user how to proceed.
- Add one section per agent session. Use a stable client session or thread ID when
  available. Otherwise create a timestamp-based session key on first write and
  add a short random suffix. Reuse that key for the active conversation. A fresh
  session starts a new section.
- Keep the file across turns. The accounting boundary is the agent session, not an
  individual turn.
- Record each finding once. Update an existing entry instead of duplicating it.
- Assign monotonically increasing `D001`, `D002`, and similar IDs within each
  session section. The stable identity is `<session-key>/D001`.
- Treat the log as a shared append-oriented file. Never rewrite it from a cached
  copy. Immediately before each mutation, re-read the current file and apply the
  smallest append or in-place patch possible. Re-read after the mutation and verify
  the sentinel, the new or updated entry, and all previously observed entries. If
  the patch or verification detects a concurrent change, retry against the latest
  file instead of overwriting it.
- Keep each finding on one compact line using this shape:

```markdown
## Session `<session-key>`
- D001 | P2 | <title> | <file:line> | source: <artifact#finding> | why: <brief reason> | fix: <brief direction> | value: H/M/L | effort: XS/S/M/L
```

### Turn-End Reporting

This reporting rule applies only to findings recorded in a non-GitHub
`DEFERRED.md`. GitHub-routed findings use issue IDs in the normal handoff and do
not contribute to this session count.

At the end of every turn that used `agent-loops` and added log entries, report both
the new entries and the active session total in one sentence:

```text
Deferred 3 P2 and 5 P3 fixes this turn. Session total: 9 (4 P2, 5 P3).
```

Do not print a zero-count sentence when the turn added no deferred findings.
The session total counts only the active session section, not findings carried from
earlier sessions.

#### Usage Totals

At the end of every turn that ran `specialist-review` or `diff-test-audit`, report
the session's loop usage alongside the deferred count. Run:

```bash
"$SKILL_DIR/scripts/loop-metrics.py" summary
```

Report it as one line per loop that ran, plus the session total:

```text
Loop usage this session: 4 review calls, 61,204 in / 18,330 out, $0.74, 3m12s.
Code review 2 cycles (breaker clean), test audit 1 cycle.
```

Before reporting, close out each loop that finished so the outcome, the cycle
count, and the breaker state are in the ledger rather than only in the transcript:

```bash
"$SKILL_DIR/scripts/loop-metrics.py" close --loop code-review \
  --task "$AGENT_LOOPS_TASK" --cycles 2 --outcome accepted --human none
```

Close every loop that reached an end, including the ones that went badly. A
rejected or abandoned task that is never closed silently disappears from the
denominator, which makes every model look better than it was. If a loop is still
open at turn end, leave it open: `report` counts it separately and never reads it
as a success.

Rules:

- Report totals, not per-invocation rows. The turn-by-turn breakdown stays
  available through `loop-metrics.py list` and is produced on request, not by
  default.
- Print the cost as the ledger prints it. A trailing `+` means a provider in the
  total reported tokens but no cost, so the figure is a floor. Do not round the
  `+` away or present a floor as exact.
- Do not print a usage line when the turn ran no loops.
- Never reconstruct these numbers from memory or from the transcript. Read them
  from `loop-metrics.py`, which is the record.

### Session Wrap-Up

When you reasonably believe the current turn will end the agent session, read all
open entries in the agent-owned log and:

1. Give one concise summary line per issue.
2. Identify one **Top Issue**, the most important or highest-return fix after
   considering severity, user impact, risk reduction, dependency unblocking, and
   effort.
3. Identify the three **Quick Wins** with the best value-to-effort ratio. If fewer
   than three qualify, list only those that do.
4. For each recommendation, give a confidence percentage and band, the supporting
   evidence, residual uncertainty, and what could materially change the ranking.
5. Ask the user to choose exactly one: **Top Issue**, **Quick Wins**, **All Issues**,
   or **None**.

Do not delete the log while waiting for the choice. A selection applies to the
snapshot of issues presented. **Top Issue**, **Quick Wins**, and **None** intentionally
leave any unselected issues unfixed; those issues are not carried forward after
cleanup. If selected work spans multiple turns, keep using the same log until all
selected work is complete.

### Fresh-Session Recovery

When a fresh agent session is asked about deferred fixes, locate an agent-owned
root `DEFERRED.md`, summarize every open entry, identify the Top Issue and Quick
Wins, and present the same four choices. Do not require the original session context.

### Cleanup After the Choice

After the selected work is complete, or immediately after **None** is selected:

1. Complete and verify selected fixes through the applicable code, test, and lint
   loops.
2. Resolve and validate the exact path `<repository-root>/DEFERRED.md`.
3. Confirm it is a regular file with the exact ownership sentinel. In a Git
   repository, also confirm the file is untracked.
4. Run `trash -- "<repository-root>/DEFERRED.md"` without another prompt.
5. Verify the path no longer exists.
6. Give a very concise summary of fixes completed, then state that the log was
   moved to trash. If **None** was selected, state that no fixes were applied.

The user's choice authorizes this exact cleanup. Never use `rm` as a fallback. If
`trash` is unavailable or validation fails, leave the file in place and report that
cleanup is blocked. Do not delete the log when selected work is incomplete.

### GitHub Issue Template

Use the repository's issue template when one exists. Otherwise include at least:

```markdown
## [P2/P3] [Module]: [Brief description]

**Source:** [Code Review / Test Audit] iteration N
**Severity:** P2 | P3
**Module:** [file path]

### Description
[What's missing or what could be improved]

### Context
[Why this was deferred — not blocking but worth addressing]

### Suggested approach
[Brief guidance on how to address]

### Acceptance criteria
[How to verify this is done]
```

### GitHub Filing Rules

- Within GitHub Issues, follow compatible repository task-management guidance when
  it conflicts with the filing defaults below. Tracker selection is governed by
  Repository Task-Management Routing above.
- Create one issue per finding unless repository guidance says to group them. Do
  not batch unrelated findings.
- Use only labels defined by the repository. Discover them with the available
  GitHub tooling, such as `gh label list`, and check issue-template front matter.
  Do not invent labels.
- Issues from test audits reference the specific behavior from the gap report.
- Issues include enough context that a different agent (or human) can pick them up without re-auditing.

---

## Operational Notes

### Agent Responsibilities Summary

**You (Codex / Gemini) are responsible for:**
- Reading and understanding the task spec
- Decomposing the task into atomic commits (one logical change each)
- Writing implementation code — one atomic commit at a time
- Writing test code
- Running the full test suite before every commit
- Using `git atomic commit` for all commits (not `git commit`) unless explicitly approved otherwise
- Running the text gate on every human-facing text change, each commit message, and the final handoff; fixing every finding before proceeding
- Committing at the end of every loop exit (code change, test writing, lint gate)
- Running `"$SKILL_DIR/scripts/specialist-review.sh" --git -- <your-files>` after implementation; on remediation cycles, scope to remediated files and pass `--prior-review "$REVIEW_FILE"`
- Running `"$SKILL_DIR/scripts/diff-test-audit.sh" <module> --git` (diff-scoped) for initial audit and each re-audit; reach for the `test-review` skill if you need a full module audit instead
- Preserving fallback review/audit artifacts in `.cortex/reviews/` when Claude is unavailable
- Falling back to another model family before the same-model last resort when Claude is unavailable
- Fixing ONLY the findings the independent review/audit artifact identifies (no scope creep during remediation)
- Discovering and running the project linter after both loops exit
- Running auto-fix first, then manually fixing remaining lint issues
- Verifying tests still pass after lint fixes
- Escalating if lint cannot be resolved in 2 cycles
- Routing P2/P3 findings to GitHub Issues or the session log when loops exit
- Escalating when circuit breaker triggers

**You are NOT responsible for:**
- Reviewing your own code (an independent reviewer does this)
- Judging your own test coverage or quality (an independent auditor does this)
- Deciding whether a finding is valid (if you disagree, note it in the remediation and let the next review re-evaluate — do not silently skip findings)

### Disagreeing with Review Findings

If the reviewer flags something you believe is incorrect:
1. Do NOT silently ignore the finding.
2. In your remediation response, explicitly state: `Disputed P1-003: [your reasoning]`
3. Run the next review pass with the dispute noted in your commit/changes or fallback review materials.
4. The next review pass will either accept your reasoning or reaffirm the finding with additional context.
5. If still disputed after 2 cycles, escalate to human — do not loop forever on a disagreement.

### What "Escalate to Human" Means

When the circuit breaker triggers:
1. Stop all loops.
2. Produce a structured summary:
   - What was attempted
   - What findings remain unresolved
   - Why they persist (agent's best assessment)
   - Recommended human action
3. Do not attempt creative workarounds to avoid escalation.

### Metrics (Track If Tooling Supports)

Per loop run:
- Number of iterations before exit
- Findings by severity per iteration
- Number of findings that regressed (fixed then reappeared)
- Time per iteration
- Circuit breaker activations

These metrics help tune the loop — if you're consistently hitting 3 iterations, either the review checklist is too strict or the implementer instructions need work.

---

## Quick Reference: The Full Pipeline

```
1. TASK SPEC arrives
       │
       ▼
2. DECOMPOSE into atomic commits
   └── Each commit = one logical change, reviewable in isolation
       │
       ▼
3. FOR EACH atomic commit:
   │
   ├── CODE CHANGE LOOP
   │   ├── You: implement ONE commit's worth of change
   │   ├── specialist-review → Claude reviews diff, else non-self provider, else same-model last resort, else fresh-context Codex (max 3 cycles)
   │   ├── You: remediate P0/P1 → re-review with prior artifact
   │   ├── Track P2/P3 findings
   │   ├── Run tests → Pass?
   │   ├── Text gate → fix every finding → re-scan clean
   │   └── git atomic commit "type(scope): summary" <files>
   │       │
   │   ├── TEST WRITING LOOP
   │   │   ├── diff-test-audit → Claude audits, else non-self provider, else same-model last resort, else fresh-context Codex
   │   │   ├── Human: scope approval (P0/P1 auto-approved)
   │   │   ├── You: write tests (testing-standards.md)
   │   │   ├── You: verify tests pass locally
   │   │   ├── diff-test-audit → re-audit using the same reviewer chain (max 3 cycles)
   │   │   ├── You: remediate P0/P1 gaps and bad tests
   │   │   ├── Track P2/P3 findings
   │   │   ├── Run full test suite → Pass?
   │   │   ├── Text gate → fix every finding → re-scan clean
   │   │   └── git atomic commit "test(scope): summary" <files>
   │   │       │
   │   └── LINT GATE
   │       ├── You: discover project linter
   │       ├── You: run auto-fix if available
   │       ├── You: run lint check (max 2 cycles)
   │       ├── You: remediate remaining issues
   │       ├── Run full test suite → Pass?
   │       ├── Text gate → fix every finding → re-scan clean
   │       └── git atomic commit "style(scope): summary" <files>
   │
   └── Next atomic commit (back to step 3)
       │
       ▼
4. DEFERRED FINDING WRAP-UP
   └── P2/P3 findings → GitHub Issues or session log
       │
       ▼
5. PR READY FOR HUMAN REVIEW
   └── Text gate → final handoff is clean
```
