# Writing the Task Spec

The spec is the whole interface. grok gets no conversation, no clarifying
questions, and no view of what you were thinking. It gets one file and then it
starts editing. Everything you leave implicit becomes a coin flip, and every
coin flip that lands wrong costs a review cycle.

Write the spec to `.agents/grok/<slug>/spec.md` and hand that path to
`grok-dispatch.sh --prompt-file`.

## Template

```markdown
# Task: <one line, imperative>

## Context
<Why this change exists. The bug's symptom, the feature's user, the
constraint that forced the refactor. Two or three sentences.>

## Change
<What to do, as specific bullets. Name files and functions.>

- ...
- ...

## Out of scope
<What not to touch. This is the section that prevents scope creep.>

- ...

## Definition of done
<Observable conditions someone could check.>

- ...

## Constraints
- Edit only the files listed above.
- Do not commit and do not stage. Leave changes in the working tree.
- <build/test command the change must keep passing>

## Evidence and reporting contract
<Copy the required prompt block from references/evidence-contract.md.>
```

## What earns its place

**Name the files.** "Fix the parser" invites grok to reorganize a package.
"Edit `src/net.py`, function `parse_port`" does not.

**Say what done looks like in terms someone could check.** "Reject ports outside
1-65535 with a ValueError" is checkable. "Make it more robust" gives grok
nothing to aim at.

**Include the build or test command.** grok can run it. If you give it a way to
verify its own work, it uses it, and cycle 1 comes back better.

**Include the evidence contract.** Read `references/evidence-contract.md` and
copy its required prompt block into the spec. Grok's report remains a claim set,
not proof. The orchestrator independently checks it after dispatch.

**Write the out-of-scope section even when it feels obvious.** This is the
highest-leverage part of the spec. An agent with file-edit permissions and no
stated boundary will helpfully reformat things.

## What to leave out

**Your global rules.** grok already loads `~/.claude/CLAUDE.md` and
`~/.claude/rules/`. Restating the commit conventions burns tokens and adds
nothing.

**Anything you actually need enforced.** A rule in the spec is a request. Put it
in a `--deny` rule instead, where it is a wall. `grok-dispatch.sh` already blocks
commits, pushes, history rewrites, and sudo.

**The review criteria.** grok is the implementer. Handing it the reviewer's
checklist teaches it to write code that passes the checklist, which is a
different thing from correct code.

## Tests: decide, then say so

Pick one and state it in the spec:

- **grok writes them.** Put the test files in the Change section and name the
  runner in Constraints.
- **Tests come later.** Say so in Out of scope.

If the spec is silent, the reviewer will file a P1 for missing coverage on a
change where tests were never the point, and you will spend a cycle triaging a
finding you caused. This is a real failure mode, not a hypothetical: it happened
on the first task built with this skill.

## Sizing

One spec is one atomic commit's worth of change. Same rule as `agent-loops`, and
for the same reasons: the review stays focused, the remediation stays scoped,
and a bad outcome is one `git worktree remove` rather than an unpicking job.

A spec that needs two "and" clauses to describe is two specs. Use separate slugs.
Run them in parallel only when their owned paths are disjoint and neither depends
on the other. Read `references/multi-worker-orchestration.md` before dispatching
more than one worker.

## Worked example

```markdown
# Task: harden parse_port

## Context
`parse_port` passes its argument straight to `int()`. Malformed config values
surface as an uncaught ValueError from deep in the network layer, where the
traceback says nothing about which config key was wrong.

## Change
- In `src/net.py`, validate the input to `parse_port(raw)`:
  - Non-integer input raises `ValueError` naming the offending value.
  - Ports outside 1-65535 raise `ValueError` naming the offending value.
  - Booleans are rejected rather than coerced to 0 and 1.
- Keep the signature unchanged.

## Out of scope
- Callers of `parse_port`.
- Tests. They land in a follow-up task.
- Any other function in `src/net.py`.

## Definition of done
- `parse_port("443")` returns `443`.
- `parse_port("abc")`, `parse_port(0)`, `parse_port(70000)`, and
  `parse_port(True)` each raise `ValueError` mentioning the input.

## Constraints
- Edit only `src/net.py`.
- Do not commit and do not stage. Leave changes in the working tree.
- `python -m pytest tests/unit` must still pass.

## Evidence and reporting contract

- Inspect a file, symbol, command, or configuration before making a claim about it.
- Never claim that you ran a command unless you executed it in this session.
- Never invent command output, exit codes, file contents, paths, APIs, tests, or tool results.
- Do not simulate edits, tests, reviews, or terminal output.
- Label anything you could not verify as `UNVERIFIED` and explain why.
- If a required command cannot run, report `BLOCKED` with the exact command and error.
- Finish with the Worker report structure from the evidence contract reference.
```
