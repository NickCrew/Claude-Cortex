# Cortex Git Transaction Safety and Standalone CLI Plan

**Status:** Done. Shipped as the standalone `git-atomic` CLI, not the
`cortex-git` name used throughout this plan. The source now lives in its own
repository at `~/source/git-atomic` (v0.6.0), installed as `git-atomic` and
invoked as `git atomic`. Command names below are historical.
**Created:** 2026-08-15
**Updated:** 2026-08-27
**Scope:** Harden the existing `cortex git` commands, then extract the proven
transaction layer into a standalone `cortex-git` CLI.
**Compatibility:** Git Tower and ordinary Git workflows are mandatory.
**Estimated effort:** 10 to 14 engineer-days.

## Outcome

Deliver the work in two releases:

1. **Release A:** Make the existing Cortex Git commands transaction-safe.
2. **Release B:** Extract the proven behavior into a standalone `cortex-git` CLI,
   while retaining a temporary `cortex git` compatibility adapter.

The result must operate on an ordinary Git repository. Tower, command-line Git,
IDE integrations, hooks, remotes, stashes, and worktrees must continue to see the
same branches, commits, refs, working tree, and index.

## Non-Negotiable Contracts

- Use ordinary Git branches, commits, refs, indexes, hooks, remotes, stashes, and
  worktrees.
- Do not introduce a synthetic workspace branch, virtual branch model, shadow
  repository, or alternate repository state that Tower cannot understand.
- Do not install hooks automatically or intercept `git` through `PATH`.
- Preserve unrelated staged files, chunks, and lines exactly, including staging
  created through Tower.
- Serialize Cortex operations with a Cortex-owned lock. Do not treat that lock as
  protection against Tower or raw Git activity.
- Detect concurrent external index changes with fingerprints and fail closed.
- Clean up Cortex locks and temporary files on every normal, error, and signal exit.
- Run normal Git hooks. Do not use `--no-verify` as a safety shortcut.
- Never delete Git's own `index.lock`.

## Architecture

```text
Tower and raw Git
        |
        +--------------------------+
        |                          |
        v                          v
ordinary Git repository     cortex-git CLI
                                   |
                             IndexTransaction
                                   |
                   +---------------+---------------+
                   v               v               v
             Cortex lock      index snapshot   postconditions
             and owner        and fingerprint  and diagnostics
                                   |
                                   v
                              ordinary Git
```

`IndexTransaction` is the shared safety boundary. Commands describe their intended
paths and operation, while the transaction layer owns locking, snapshots,
concurrency detection, restoration, and final verification.

## Release A: Harden Cortex Git

### Phase 1: Specify transaction outcomes

**Estimate:** 0.5 to 1 day

Define three explicit outcomes:

- `committed`: Git created the intended commit and all postconditions passed.
- `rolled_back`: No intended commit remains and Cortex restored the original index.
- `recovery_required`: Cortex cannot prove either safe outcome and provides
  recovery data without guessing or deleting Git state.

Record these invariants as executable test assertions:

1. Compare unrelated staging using `git diff --cached --binary` before and after.
2. Leave unrelated working-tree content unchanged.
3. Include only intended paths in the commit.
4. Leave no Cortex lock or temporary index after completion.
5. Pass canonical literal paths to Git so pathspec metacharacters remain literal.
6. Place a Cortex lock beside the active index, giving each linked worktree an
   independent lock where Git gives it an independent index.
7. Detect external index mutation before any restore or final write and fail closed.

Run a short design spike comparing operations on the active index with an isolated
temporary `GIT_INDEX_FILE`. Choose the approach that preserves Tower staging
exactly while maintaining correct hook behavior. Document the selected hook and
index semantics before implementation.

### Phase 2: Add real-Git characterization tests

**Estimate:** 1.5 to 2 days

Build tests around temporary repositories and the real Git executable. Cover:

- unrelated staged content surviving successful and failed commits
- files containing both staged and unstaged changes
- additions, deletions, renames, binary files, symlinks, and dangling symlinks
- intended and unrelated changes overlapping in the same file
- invocation from a repository subdirectory
- filenames containing glob and pathspec characters
- an unborn repository with no initial commit
- patch allowlist enforcement
- hook success, failure, stdout, and stderr
- interruption through supported termination signals
- serialization of two Cortex operations in the same worktree
- independent operations in linked worktrees
- Tower-like or raw Git index mutation during a Cortex transaction
- the known regression where an unrelated staged path disappeared after
  `cortex git commit`

These tests establish current behavior before changing command internals and become
the extraction contract for the standalone package.

### Phase 3: Implement `IndexTransaction`

**Estimate:** 2 to 3 days

Add `claude_ctx_py/git/transaction.py` with typed transaction state, outcomes, and
diagnostic records. The component should:

1. Resolve the active index with `git rev-parse --git-path index`.
2. Acquire a Cortex-owned lock atomically beside that index.
3. Record lock ownership, process ID, creation time, and lease information.
4. Capture the starting `HEAD`, index fingerprint, staged binary patch, status, and
   a scoped working-tree fingerprint.
5. Canonicalize and validate literal intended paths.
6. Detect partial staging and intended-path overlap before mutation.
7. Isolate the intended index entries using the strategy selected in Phase 1.
8. Run the Git operation and its hooks without suppressing verification.
9. Restore unrelated staged state only when the index fingerprint proves it is safe.
10. Verify the resulting commit, index, working tree, and cleanup postconditions.
11. Preserve recovery artifacts and return `recovery_required` if safe restoration
    cannot be proven.
12. Clean up through structured exception handling and signal-aware shutdown.

Extend the Git runner only as needed to support explicit environments, exact
stdout and stderr capture, and typed process results.

### Phase 4: Migrate `cortex git commit`

**Estimate:** 1 to 1.5 days

Move commit isolation and restoration into `IndexTransaction`. Keep the public
command signature and human-readable messages stable for the first release where
possible.

Change `--force` so it never deletes Git's `index.lock`. Deprecate its previous
meaning if necessary. Breaking a stale Cortex lock must become a separate,
explicit, owner-aware operation.

Exit gates:

- only intended paths appear in the new commit
- unrelated staged binary diff is byte-for-byte equivalent
- hook failures produce `rolled_back` when safe rollback is possible
- concurrent external mutation produces `recovery_required`
- no Git-owned lock is removed

### Phase 5: Migrate `cortex git patch`

**Estimate:** 1 to 1.5 days

Use the same transaction component for patch commits. Retain the current allowlist
policy, use commit semantics that do not accidentally widen the pathspec, and route
every early return through transaction cleanup.

Add patch-specific assertions for partially staged files, deleted paths, renamed
paths, binary patches, rejected allowlist paths, and hook failures.

### Phase 6: Add diagnostics and machine-readable output

**Estimate:** 1 to 1.5 days

Provide inspectable commands before standalone extraction:

```text
cortex git status --json
cortex git commit --dry-run ...
cortex git patch --dry-run ...
cortex git lock status --json
cortex git lock break --confirm
```

Version the JSON schema. Include the repository root, active index path, starting
and ending `HEAD`, intended paths, unrelated staged-change count, lock ownership,
transaction outcome, cleanup state, and recovery artifact locations when present.

Human-readable output should explain what Cortex preserved, what changed, and the
next recovery action. It must not expose secrets from hooks, remotes, or environment
variables.

## Release B: Extract `cortex-git`

### Phase 7: Create the standalone package

**Estimate:** 2 to 3 days

Create a separately installable `cortex-git` package with these initial commands:

- `status`
- `commit`
- `patch`
- `push`
- `stash`
- `branch`
- `worktree`
- `lock`

Package requirements:

- standard library plus the installed Git executable where practical
- macOS, Linux, and Windows support
- no dependency on Cortex asset, agent, skill, memory, or TUI configuration
- configurable policy separated from transaction mechanics
- ordinary Git state as the only repository model
- stable human output and versioned JSON output

Keep `cortex git` as a compatibility adapter for at least one release. Prefer a
process boundary using the versioned JSON contract so Cortex does not import the
standalone package's internals. Migrate the TUI worktree facade only after the CLI
contract is stable.

### Phase 8: Qualify Tower and release the CLI

**Estimate:** 1 day

Run the automated transaction suite on all supported operating systems and complete
a manual Tower checklist:

1. Stage files, chunks, and individual lines in Tower.
2. Run each mutating `cortex-git` command from a terminal.
3. Refresh Tower and confirm the staged and unstaged views remain exact.
4. Exercise hook success and hook failure.
5. Modify staging in Tower during a paused Cortex test transaction and confirm the
   CLI refuses unsafe restoration.
6. Confirm branches, commits, stashes, remotes, and worktrees remain ordinary Git
   objects that Tower can manage.

Release the standalone CLI only after both automated and Tower checks pass.

## Documentation and Legacy Migration

Update these consumers with the final command and safety contracts:

- `site/guides/git-workflow.md`
- `docs/reference/cortex-git.1`
- `docs/reference/bin-utilities.md`
- `skills/atomic-commits/SKILL.md`
- `skills/agent-loops/SKILL.md`
- `rules/git-rules.md`
- installer aliases and shell completions

Make legacy helpers under `bin/` delegate to the new executable or mark them as
deprecated with a dated removal path. Do not leave a second implementation that
can bypass transaction guarantees.

## Atomic Implementation Sequence

Land the work as reviewable commits in this order:

1. transaction contract and real-Git characterization tests
2. Cortex lock, snapshot, fingerprint, and path normalization
3. rollback, signal handling, and postcondition verification
4. commit migration
5. patch migration
6. diagnostics and versioned JSON contract
7. documentation and legacy-helper migration
8. standalone package extraction
9. Cortex compatibility adapter
10. TUI worktree adapter
11. cross-platform and Tower qualification

Because the current `main` checkout contains unrelated changes, implementation
should begin in a dedicated `.worktrees/<task>` worktree when the implementation
branch is authorized. Creating the plan does not create a branch or worktree.

## Effort Estimate

| Workstream | Estimate |
| --- | ---: |
| Transaction-safe commit and patch behavior | 6 to 8 engineer-days |
| Diagnostics and JSON contract | 1 to 2 engineer-days |
| Standalone extraction and Cortex adapters | 3 to 4 engineer-days |
| **Total** | **10 to 14 engineer-days** |

The estimate assumes one engineer familiar with the current commands and excludes
package registry approval, signing infrastructure, and extended beta support.

## Primary Risks

- Tower or raw Git changes the index while Cortex is preparing a rollback.
- Hooks behave differently under an alternate index.
- Linked worktrees resolve distinct index and lock paths incorrectly.
- The process stops after `HEAD` advances but before index reconciliation finishes.
- Hooks intentionally modify the index.
- Post-commit reconciliation mistakes a successful commit for a safe rollback case.
- A legacy helper bypasses the shared transaction component.

Mitigate these risks with real-Git integration tests, explicit transaction states,
fingerprint checks before restoration, recovery artifacts, and a single shared
mutation boundary.

## Definition of Done

- Unrelated staged content has the exact same binary diff before and after every
  successful operation.
- Commits contain only the intended paths and hunks.
- Cortex installs no synthetic Git state, hooks, or `PATH` interception.
- Every failure reports `rolled_back` or `recovery_required` accurately.
- No Cortex lock or temporary file remains after completed operations.
- The manual Tower compatibility checklist passes.
- Cross-platform real-Git tests pass on macOS, Linux, and Windows.
- User, reference, skill, and rule documentation describe the current behavior.
- The `cortex git` compatibility adapter works through the documented boundary.
- Every legacy mutating helper delegates to the transaction layer or is removed.

## Recommendation Confidence

## Implementation Tracking

### 2026-08-27: transaction implementation and standalone extraction complete

Release A now uses one typed transaction boundary for full-file and patch
commits. It resolves the worktree-specific active index, takes an owner-aware
Cortex lock, prepares an isolated index, runs commit hooks, creates an ordinary
commit object, publishes through an exact ref compare-and-swap, and reconciles
the active index while holding Git's index lock. Existing Git locks are never
removed.

The transaction records a durable journal before temporary index content is
created. Supported signals use structured cleanup. Forced termination leaves a
journal with every prepared or reconciliation index path, and
`cortex-git lock recover --confirm` completes only states proven by HEAD and
index evidence. Pre-publication conflicts return `rolled_back`; ambiguous
post-publication states return `recovery_required` with exit code 2.

Diagnostics now include versioned JSON for status, dry runs, lock status, and
mutating commit or patch outcomes. Lock break and recovery are separate,
confirmed commands. Hook output is not copied into diagnostics.

Release B ships from `packages/cortex-git` as a separately installable wheel.
The wheel uses the same dependency-free Git package source as the temporary
`cortex git` adapter, copied into a Windows-safe package tree with byte parity
enforced by the test suite. There is no second mutation implementation. The
initial command set covers status, commit, patch, push, stash, branch, worktree,
and lock operations. The legacy `bin/committer` now delegates to this boundary
and refuses its old Git-lock deletion behavior.

Local real-Git tests cover index preservation, path literals, partial staging,
hooks, binary files, deletions, renames, symlinks, unborn repositories,
subdirectory invocation, linked worktrees, same-worktree serialization,
external HEAD and index races, supported signals, forced process termination,
and journal recovery. The dedicated GitHub Actions workflow runs the suite on
macOS, Linux, and Windows, and smoke-tests the standalone wheel on Python 3.9.

Release qualification still requires the workflow to pass remotely and the
manual Tower checklist in Phase 8. Those are release gates, not claims from the
local implementation run.

### 2026-08-16: transaction foundation lane blocked at final audit gate

The transaction foundation and full-file commit implementation exists only in
the isolated `transactional-commit` Grok worktree. It has not been landed into
`main`. Its final source review reported no P0 or P1 findings, and its focused
verification passed.

Two explicitly authorized test-only lanes added regressions for:

- committing a dangling symlink
- rollback when staging a new requested file fails
- deleting a tracked filename containing Git pathspec metacharacters
- releasing the Cortex lock after an out-of-repository path failure
- failing closed when forced lock recovery cannot determine owner liveness
- rollback and lock cleanup after an unexpected transaction exception
- refusing symlink and directory objects at the Cortex lock path

The final lane passed 94 focused tests and Black in fresh verification. Its third
and final unified test audit still reported one P1 behavior gap: an absolute path
for a staged deletion can reach the `HEAD:<path>` fallback unchanged, but Git's
object-path syntax requires a repository-relative path. The implementation needs
to normalize that fallback and add a real-Git regression for the scenario.

The Grok delegation three-cycle circuit breaker is reached, so none of the
isolated implementation or test lanes is accepted or landed. Continue only after
an explicit decision on the remaining production defect.

### Tracked P2 follow-ups

- Consolidate duplicated path validation between `commit.py` and
  `transaction.py`.
- Remove the old Git-lock recovery helper from `commit.py` when patch migration
  no longer imports it.
- Decide whether the unused `load_cortex_lock_payload` and reserved
  `RECOVERY_REQUIRED` outcome should be implemented now or removed until needed.
- Add coverage for new filenames containing pathspec metacharacters.
- Add coverage for non-`EEXIST` Cortex lock creation failures and partial-write
  cleanup.
- Add coverage for multi-file path canonicalization failure ordering.
- Add coverage for invalid PID guards and empty active-index output.
- Document that automatic stale-lock recovery remains conservative across hosts.

**Confidence: 90%.** The architecture directly addresses the known loss of
unrelated staged state and keeps Tower compatibility by treating ordinary Git as
the source of truth. The main residual uncertainty is hook behavior with an
alternate index. The Phase 1 spike must resolve that question before the
transaction implementation is finalized.
