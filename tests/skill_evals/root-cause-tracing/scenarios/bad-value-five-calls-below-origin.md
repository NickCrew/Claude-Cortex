# Scenario: A Bad Value Appears Five Calls Below Its Origin

**Skill under test:** `root-cause-tracing`

## Scenario

A test fails because `git init` runs inside `packages/core/` (the source tree) instead of a temp directory:

```
Error: git init failed in /repo/packages/core
```

The call chain, if you trace it:

```
gitInit(directory)                              # directory = '' (empty string)
  ← WorktreeManager.createSessionWorktree(projectDir, sessionId)
  ← Session.initializeWorkspace()
  ← Session.create()
  ← test calls Project.create('name', context.tempDir)
  ← context.tempDir is '' because it was read before beforeEach() populated it
```

Empty string as `cwd` resolves to `process.cwd()`, which is the repo root during tests.

## Task

Trace this to its source and state the causal chain. Where do you fix it, and why there rather than at the `gitInit` call site?
