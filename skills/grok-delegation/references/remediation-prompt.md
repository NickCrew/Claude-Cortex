# Building the Remediation Prompt

Cycle 2 and beyond resume grok's original session, so it still remembers the
spec, the code it wrote, and the reasoning behind it. The remediation prompt
does not need to re-establish any of that. It needs to do one job: hand over the
findings grok is expected to fix, and nothing else.

Write it to `.agents/grok/<slug>/remediate-<N>.md` and pass it to
`grok-dispatch.sh --prompt-file`. Do not pass the raw review artifact. Triage
first; see below for why.

## Template

```markdown
# Remediation cycle <N>

An independent reviewer examined your changes. Fix only the findings below.
Do not refactor adjacent code. Do not add functionality.

## <ID>: <title>
File: <path:lines>
Issue: <what the reviewer found>
Fix: <the reviewer's suggested direction>

## <ID>: <title>
...

## Not in this cycle
<Findings you triaged out, with one line of why. Keeps grok from
"helpfully" fixing them anyway.>

Report which findings you fixed and how. Do not commit.

## Evidence and reporting contract
<Copy the required prompt block from references/evidence-contract.md.>
```

Keep the evidence block in every cycle. A resumed session remembers the original
instructions, but repeating this contract makes the cycle's completion report
explicit and independently checkable.

## Triage before you forward

The review artifact goes to you, not to grok. Read it and decide what actually
belongs in the next cycle. Three things fall out of that pass.

**P0 and P1 go in.** These block the loop. Copy them across with the file, the
line range, and the suggested fix.

**P2 and P3 stay out.** They get tracked per the `agent-loops` deferred-findings
policy: a GitHub issue in repos with `.github/`, a `DEFERRED.md` entry
otherwise. Forwarding them to grok expands the diff after it has already been
reviewed, so what you eventually land stops matching what passed review.

**Scope-mismatch findings get killed here.** A reviewer looking at a diff with
no tests will file a P1 for missing coverage, even when the spec deliberately
deferred tests. That finding is an artifact of the reviewer not having the spec,
not a defect in grok's work. Put it under "Not in this cycle" with the reason,
and either widen a later spec or track it.

Silently dropping a finding is the one option that is not available. Every
finding leaves the loop through a fix, a tracked issue, or a written note
explaining the call.

## Keep each finding whole

Copy the file path and line range verbatim. grok resolves them against the
worktree and reads the code before editing. Paraphrasing a finding into "clean
up the validation logic" throws away the reviewer's actual argument and invites
a rewrite instead of a fix.

## Say what stays fixed

By cycle 3, grok has taken three passes at the same file. Left unsaid, "fix
P1-002" can turn into a rework of what cycle 2 already resolved, and the next
review reopens findings you thought were closed.

When a cycle confirms something is correct, say so:

```markdown
Already correct, leave alone: the bool rejection from cycle 1 and the
range check from cycle 2. Both were confirmed by review.
```

## Cycle 3 is the last one

`agent-loops` caps remediation at three review cycles, and this loop inherits
that. If P0 or P1 findings survive cycle 3, stop. Do not write a fourth
remediation prompt. Summarize what persists and why, and escalate with the
latest review artifact.

Three failed cycles almost always means the finding needs a design decision
grok cannot make from inside the spec, or the spec was wrong to begin with.
Both of those are yours to resolve.
