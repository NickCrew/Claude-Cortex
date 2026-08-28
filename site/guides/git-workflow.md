---
layout: default
title: Git Workflow
parent: Guides
nav_order: 13
---

# Git Workflow

`cortex-git` is a separately installable, safety-oriented Git CLI for agents and
developers. It operates on ordinary branches, refs, commits, indexes, stashes,
remotes, and worktrees, so Tower and other Git clients see the same repository
state. `cortex git` remains available as a temporary compatibility command.

## What It Is For

Use `cortex-git` when you want to:

- make an atomic commit of specific files only
- commit a reviewed diff instead of the whole working tree
- push with protected-branch safety checks
- switch branches without losing uncommitted work
- manage task-scoped worktrees

If you need advanced history surgery or another one-off operation, use raw Git
intentionally. For scoped commits and patches, use the transaction boundary.

## Atomic Commit Workflow

The most important command is:

```bash
cortex-git commit "docs(site): add git workflow guide" site/guides/git-workflow.md
```

The command keeps commits small without clearing the active index:

- it requires the commit message first
- it requires specific file paths, not directories or `.`
- it prepares intended files in an isolated index
- it preserves unrelated staged content byte for byte
- it publishes the commit through an exact ref compare-and-swap
- it detects external index or branch changes before publication
- it runs normal commit hooks without `--no-verify`
- it warns about non-conventional commit messages or suspiciously broad commits

The active index is reconciled only while Cortex owns Git's index lock. Cortex
never deletes an existing Git `index.lock`.

## Patch-Based Commit Workflow

When another tool has already prepared a diff, use:

```bash
cortex-git patch "fix(docs): tighten tmux examples" \
  --diff review.diff \
  site/guides/tmux-workflow.md
```

Or pipe a diff from stdin:

```bash
git diff -- site/guides/tmux-workflow.md | \
  cortex-git patch "docs(site): revise tmux guide" --diff - \
  site/guides/tmux-workflow.md
```

`cortex-git patch` applies the diff to an isolated index, verifies that the
staged files match the allowlist, and commits only those hunks. Existing staged
content on an intended path is rejected because the result would be ambiguous.

## Inspect Before Mutation

Dry runs report the intended paths and transaction blockers without taking a
lock or changing Git state:

```bash
cortex-git status --json
cortex-git commit --dry-run --json "fix(auth): reject expired token" src/auth.py
cortex-git patch --dry-run --json "fix(auth): reject expired token" \
  --diff auth.diff src/auth.py
cortex-git lock status --json
```

The JSON contract is versioned. It reports the repository root, active index,
starting HEAD, intended paths, staged-change count, cleanup state, lock owner,
and any recovery artifacts.

## Recover an Interrupted Transaction

A normal failure returns one of three outcomes: `committed`, `rolled_back`, or
`recovery_required`. Forced termination after HEAD advances can leave a durable
journal and reconciliation index beside the active index. Inspect them first:

```bash
cortex-git lock status --json
cortex-git lock recover --confirm
```

Recovery proceeds only when HEAD and the active-index fingerprint prove a safe
action. If either changed after the interruption, Cortex keeps the artifacts and
refuses to guess.

Break a stale Cortex lock only when no recovery journal is present:

```bash
cortex-git lock break --confirm
```

This command never removes Git's own `index.lock`.

## Branch Safety

Create a branch without switching:

```bash
cortex-git branch create docs/git-tmux-guides
cortex-git branch create docs/git-tmux-guides --from main
```

Switch only when the tree is clean:

```bash
cortex-git branch switch docs/git-tmux-guides
```

That distinction is intentional:

- `branch create` does not move the current agent off its branch
- `branch switch` refuses when the working tree is dirty

That helps agents avoid accidental context switches in a half-finished tree.

## Push Safety

Push using the tracking remote and current branch:

```bash
cortex-git push
```

Or name them explicitly:

```bash
cortex-git push origin docs/git-tmux-guides
```

Force push exists, but Cortex blocks it on protected branches such as `main`
and `master`:

```bash
cortex-git push --force origin docs/git-tmux-guides
```

This is meant to reduce the most common "agent did the dangerous obvious thing"
failure mode.

## Safe Stash Workflow

```bash
cortex-git stash save "wip docs cleanup"
cortex-git stash list
cortex-git stash apply
cortex-git stash drop --confirm
```

The safety bias here is:

- `apply` keeps the stash entry instead of popping it
- `drop` requires `--confirm`

That makes stash loss a deliberate action instead of an easy mistake.

## Worktree Workflow

`cortex-git worktree` is the cleanest way to isolate parallel tasks.

List existing worktrees:

```bash
cortex-git worktree list
```

Create one for a branch:

```bash
cortex-git worktree add docs/git-tmux-guides
```

Create from a specific base ref:

```bash
cortex-git worktree add docs/git-tmux-guides --base main
```

By default Cortex chooses a worktree base directory, creates it if needed, and
adds the directory to `.gitignore` unless you opt out with `--no-gitignore`.

You can inspect or configure the base directory directly:

```bash
cortex-git worktree dir
cortex-git worktree dir .worktrees
cortex-git worktree dir --clear
```

Remove a worktree by branch name or path:

```bash
cortex-git worktree remove docs/git-tmux-guides
```

Prune stale metadata:

```bash
cortex-git worktree prune --dry-run
cortex-git worktree prune --verbose
```

## Recommended Agent Pattern

For most implementation tasks, a good default is:

```bash
# isolate the task
cortex-git worktree add docs/git-tmux-guides --base main

# make one focused change
cortex-git commit "docs(site): add git workflow guide" \
  site/guides/git-workflow.md

# ship once reviewed
cortex-git push
```

That keeps branch state, working tree state, and commit scope easier to reason
about than raw Git does under agent pressure.

## Related

- [Tmux Workflow]({% link guides/tmux-workflow.md %}) -- run and watch agent work in named windows
- [Agent Loops]({% link guides/agent-loops.md %}) -- atomic commit discipline and quality gates
- [Export Context]({% link guides/export.md %}) -- package the right context for parallel work
