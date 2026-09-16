---
layout: default
title: Git Workflow
parent: Guides
nav_order: 13
---

# Git Workflow

`git atomic` is a separately installable, safety-oriented Git CLI for agents and
developers. It operates on ordinary branches, refs, commits, indexes, stashes,
remotes, and worktrees, so Tower and other Git clients see the same repository
state. Cortex's built-in `cortex git` is deprecated; prefer `git atomic`.

## What It Is For

Use `git atomic` when you want to:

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
git atomic commit "docs(site): add git workflow guide" site/guides/git-workflow.md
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
git atomic patch "fix(docs): tighten tmux examples" \
  --diff review.diff \
  site/guides/tmux-workflow.md
```

Or pipe a diff from stdin:

```bash
git diff -- site/guides/tmux-workflow.md | \
  git atomic patch "docs(site): revise tmux guide" --diff - \
  site/guides/tmux-workflow.md
```

`git atomic patch` applies the diff to an isolated index, verifies that the
staged files match the allowlist, and commits only those hunks. Existing staged
content on an intended path is rejected because the result would be ambiguous.

## Inspect Before Mutation

Dry runs report the intended paths and transaction blockers without taking a
lock or changing Git state:

```bash
git atomic status --json
git atomic commit --dry-run --json "fix(auth): reject expired token" src/auth.py
git atomic patch --dry-run --json "fix(auth): reject expired token" \
  --diff auth.diff src/auth.py
git atomic lock status --json
```

The JSON contract is versioned. It reports the repository root, active index,
starting HEAD, intended paths, staged-change count, cleanup state, lock owner,
and any recovery artifacts.

## Recover an Interrupted Transaction

A normal failure returns one of three outcomes: `committed`, `rolled_back`, or
`recovery_required`. Forced termination after HEAD advances can leave a durable
journal and reconciliation index beside the active index. Inspect them first:

```bash
git atomic lock status --json
git atomic lock recover --confirm
```

Recovery proceeds only when HEAD and the active-index fingerprint prove a safe
action. If either changed after the interruption, Cortex keeps the artifacts and
refuses to guess.

Break a stale Cortex lock only when no recovery journal is present:

```bash
git atomic lock break --confirm
```

This command never removes Git's own `index.lock`.

## Branch Safety

Create a branch without switching:

```bash
git atomic branch create docs/git-tmux-guides
git atomic branch create docs/git-tmux-guides --from main
```

Switch only when the tree is clean:

```bash
git atomic branch switch docs/git-tmux-guides
```

That distinction is intentional:

- `branch create` does not move the current agent off its branch
- `branch switch` refuses when the working tree is dirty

That helps agents avoid accidental context switches in a half-finished tree.

## Push Safety

Push using the tracking remote and current branch:

```bash
git atomic push
```

Or name them explicitly:

```bash
git atomic push origin docs/git-tmux-guides
```

Force push exists, but Cortex blocks it on protected branches such as `main`
and `master`:

```bash
git atomic push --force origin docs/git-tmux-guides
```

This is meant to reduce the most common "agent did the dangerous obvious thing"
failure mode.

## Safe Stash Workflow

```bash
git atomic stash save "wip docs cleanup"
git atomic stash list
git atomic stash apply
git atomic stash drop --confirm
```

The safety bias here is:

- `apply` keeps the stash entry instead of popping it
- `drop` requires `--confirm`

That makes stash loss a deliberate action instead of an easy mistake.

## Worktree Workflow

`git atomic worktree` is the cleanest way to isolate parallel tasks.

List existing worktrees:

```bash
git atomic worktree list
```

Create one for a branch:

```bash
git atomic worktree add docs/git-tmux-guides
```

Create from a specific base ref:

```bash
git atomic worktree add docs/git-tmux-guides --base main
```

By default Cortex chooses a worktree base directory, creates it if needed, and
adds the directory to `.gitignore` unless you opt out with `--no-gitignore`.

You can inspect or configure the base directory directly:

```bash
git atomic worktree dir
git atomic worktree dir .worktrees
git atomic worktree dir --clear
```

Remove a worktree by branch name or path:

```bash
git atomic worktree remove docs/git-tmux-guides
```

Prune stale metadata:

```bash
git atomic worktree prune --dry-run
git atomic worktree prune --verbose
```

## Recommended Agent Pattern

For most implementation tasks, a good default is:

```bash
# isolate the task
git atomic worktree add docs/git-tmux-guides --base main

# make one focused change
git atomic commit "docs(site): add git workflow guide" \
  site/guides/git-workflow.md

# ship once reviewed
git atomic push
```

That keeps branch state, working tree state, and commit scope easier to reason
about than raw Git does under agent pressure.

## Related

- [Tmux Workflow]({% link guides/tmux-workflow.md %}) -- run and watch agent work in named windows
- [Agent Loops]({% link guides/agent-loops.md %}) -- atomic commit discipline and quality gates
- [Export Context]({% link guides/export.md %}) -- package the right context for parallel work
