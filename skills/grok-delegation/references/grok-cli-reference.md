# grok CLI Reference for Headless Delegation

Everything here was verified against `grok` 1.0.0 by running it. Where the help
text and observed behavior disagree, observed behavior wins and the
disagreement is called out.

## The invocation that works

```bash
grok --prompt-file spec.md \
  --cwd /path/to/worktree \
  --always-approve \
  --output-format json \
  --max-turns 40 \
  --session-id "$(uuidgen | tr 'A-Z' 'a-z')" \
  --deny 'Bash(git push:*)'
```

`grok-dispatch.sh` builds exactly this. Reach for the raw CLI only when
debugging the script.

## Flags that matter

| Flag | Why |
|------|-----|
| `-p, --single <PROMPT>` | Single-turn prompt inline. Prints the response and exits. |
| `--prompt-file <PATH>` | Same as `-p`, read from a file. Preferred: specs get long, and quoting a multi-paragraph prompt through a shell is a bug factory. |
| `--cwd <DIR>` | Working directory for the session. This is what points grok at the worktree instead of your main checkout. |
| `--always-approve` | Auto-approves tool execution. Required. See the gotcha below. |
| `--output-format json` | Emits a single JSON envelope with `stopReason`, `sessionId`, `text`, `num_turns`, `usage`, and `total_cost_usd`. Parse this rather than the prose. |
| `-s, --session-id <UUID>` | Names a **new** session. Must be a valid UUID that does not already exist. |
| `-r, --resume <ID>` | Resumes an existing session by ID, with full conversation history. |
| `--max-turns <N>` | Caps agent turns. A runaway task hits this instead of your wallet. |
| `--deny <RULE>` | Permission deny rule. Enforced. See below. |
| `--model <ID>`, `--reasoning-effort <E>` | Overrides. `grok models` lists what is available to your account. |

## Gotchas, all verified by running them

### `--permission-mode acceptEdits` is not enough

Running headlessly with `--permission-mode acceptEdits` and no
`--always-approve` produces `"stopReason": "cancelled"`, zero file changes, and
exit code 0, which is indistinguishable from success at the shell. The run reads
the file, decides on the edit, and then the edit is refused with nothing on
stderr to say so.

Use `--always-approve`. Constrain it with `--deny` rules and a worktree rather
than with a weaker permission mode.

### Deny rules override `--always-approve`

This is the part that makes `--always-approve` safe enough to use. With
`--deny 'Bash(git push:*)'` in place, grok asking to run `git push --dry-run`
gets back:

```
Tool `run_terminal_command` was not executed: Denied by permission policy:
deny rule on bash matching "git push"
```

The command never reaches git. Deny rules are enforced by the CLI.
`grok-dispatch.sh` denies `git push`, `git commit`, `git add`, `git reset`, `git rebase`,
`git worktree`, `cortex git`, and `sudo` by default, because history and remotes
belong to the orchestrator.

### `--sandbox <profile>` hangs headlessly

`grok -p "..." --sandbox workspace` produced no output and no exit for 75
seconds before being killed. A bogus profile name errors instantly, so the flag
parses fine; the session itself never completes. Do not add `--sandbox` to a
headless invocation. Isolation comes from running in a throwaway worktree.

Because a hang is a live failure mode, always wrap grok in `timeout`.

### grok reads your Claude configuration

`grok inspect` shows it loading `~/.claude/CLAUDE.md`, everything in
`~/.claude/rules/`, and the project's `Agents.md`. Your global rules reach grok
for free, which is mostly good: it already knows the commit conventions and the
em dash rule.

Two consequences. First, do not repeat those rules in the spec. Second, rules
are not enforcement, so anything that actually matters goes in a `--deny` rule.

### `stopReason` is the real exit code

grok exits 0 on outcomes that are not success. Check `stopReason` in the JSON
envelope:

| `stopReason` | Meaning |
|--------------|---------|
| `end_turn` | Finished normally. The only value that means the diff is complete. |
| `cancelled` | A tool call was refused. Partial or zero changes. |
| `max_turns` | Hit the turn cap mid-task. Partial changes. |

`grok-dispatch.sh` exits non-zero on anything other than `end_turn`, because a
review of a half-finished diff wastes a review cycle and produces findings about
code grok was still in the middle of writing.

## The JSON envelope

```json
{
  "text": "prose report of what changed",
  "stopReason": "end_turn",
  "sessionId": "d2ad7e33-8393-4275-b164-cfb56c0f7b94",
  "num_turns": 7,
  "total_cost_usd": 0.1197932,
  "usage": {
    "input_tokens": 27852,
    "output_tokens": 230,
    "cache_read_input_tokens": 27904,
    "total_tokens": 55986
  }
}
```

`total_cost_usd` is per cycle. `grok-worktree.sh status <slug>` sums it across
the task so you can see what a loop cost before starting another one.

## Session continuity

A resumed session keeps the full conversation. Cycle 2 of a task knows what
cycle 1 built and why, so remediation prompts can cite a finding without
re-explaining the change.

```bash
SID=$(uuidgen | tr 'A-Z' 'a-z')
grok --prompt-file spec.md      --cwd "$WT" --always-approve -s "$SID" --output-format json
grok --prompt-file findings.md  --cwd "$WT" --always-approve -r "$SID" --output-format json
```

The returned `sessionId` matches the one passed in. `grok-dispatch.sh` stores it
in `state.json` after cycle 1 and resumes automatically from then on.
