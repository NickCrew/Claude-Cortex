#!/usr/bin/env bash
#
# grok-worktree.sh — Manage the disposable git worktree a delegated grok task runs in.
#
# grok edits files in an isolated worktree, never in your main checkout. That
# keeps the review diff scoped to exactly what grok did, leaves your dirty state
# alone, and makes a bad run a one-command discard.
#
# Usage:
#   grok-worktree.sh create <slug> [--ref <ref>]
#   grok-worktree.sh path <slug>
#   grok-worktree.sh base <slug>
#   grok-worktree.sh run-id <slug>
#   grok-worktree.sh sync <slug>
#   grok-worktree.sh diff <slug> [--stat]
#   grok-worktree.sh status <slug>
#   grok-worktree.sh land <slug> [--dry-run]
#   grok-worktree.sh remove <slug> [--force] [--purge]
#   grok-worktree.sh list
#
# Commands:
#   create   Create .grok-work/<slug> on branch grok/<slug>, based on --ref
#            (default: current HEAD). Writes .agents/grok/<slug>/state.json.
#            Prints the worktree path to stdout.
#   path     Print the worktree path for <slug>.
#   base     Print the base commit sha the worktree was created from.
#   run-id   Print the durable experiment run id for this task.
#   sync     Mark grok's new files intent-to-add inside the worktree so they
#            show up in diffs. Run before review and before land.
#   diff     Print grok's full diff (base..worktree, including new files).
#   status   Print a human-readable summary of the task's state.
#   land     Apply grok's diff into the main working tree, unstaged, so you can
#            commit it yourself with `git atomic commit`.
#   remove   Delete the worktree and its branch. Refuses unless the task was
#            landed, or --force is given.
#   list     List every grok task worktree in this repository.
#
# Notes:
#   - Nothing is ever committed inside the worktree. `sync` uses `git add -N`
#     (intent-to-add, no content staged) and only ever touches the disposable
#     worktree's index, never your main repository's index.
#   - `land` deliberately leaves changes unstaged. Staging and committing are
#     yours to do through `git atomic commit`.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=./grok-common.sh
source "$SCRIPT_DIR/grok-common.sh"

REPO_ROOT="$(grok_repo_root)" || true
if [[ -z "${REPO_ROOT:-}" ]]; then
  echo "Error: Not inside a git repository." >&2
  exit 1
fi

usage() {
  sed -n '2,45p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

cmd_create() {
  local slug="${1:-}"
  shift || true
  local ref="HEAD"

  while [[ $# -gt 0 ]]; do
    case "$1" in
    --ref)
      shift
      ref="${1:-HEAD}"
      shift
      ;;
    *)
      echo "Error: Unknown option for create: $1" >&2
      return 1
      ;;
    esac
  done

  grok_validate_slug "$slug" || return 1

  local worktree branch state_dir state_file base_sha run_id
  worktree="$(grok_worktree_path "$REPO_ROOT" "$slug")"
  branch="$(grok_branch_name "$slug")"
  state_dir="$(grok_state_dir "$REPO_ROOT" "$slug")"
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"

  if [[ -e "$worktree" ]]; then
    echo "Error: Worktree already exists: $worktree" >&2
    echo "  Reuse it, or remove it first: grok-worktree.sh remove $slug --force" >&2
    return 1
  fi

  if git show-ref --verify --quiet "refs/heads/$branch"; then
    echo "Error: Branch '$branch' already exists." >&2
    echo "  Remove the previous task first: grok-worktree.sh remove $slug --force" >&2
    return 1
  fi

  if ! base_sha="$(git rev-parse --verify "$ref^{commit}" 2>/dev/null)"; then
    echo "Error: Cannot resolve ref '$ref' to a commit." >&2
    return 1
  fi
  run_id="${MODEL_WORKFLOW_RUN_ID:-$(python3 -c 'import uuid; print(uuid.uuid4())')}"

  mkdir -p "$(dirname "$worktree")" "$state_dir/reviews"
  git worktree add --quiet -b "$branch" "$worktree" "$base_sha"

  grok_state_set "$state_file" \
    "slug=$slug" \
    "branch=$branch" \
    "worktree=$worktree" \
    "base_ref=$ref" \
    "base_sha=$base_sha" \
    "run_id=$run_id" \
    "created_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    "landed=false" \
    "cycles=[]" \
    "cycle_count=0"

  echo "Created worktree on branch $branch (base ${base_sha:0:12})" >&2
  printf '%s\n' "$worktree"
}

cmd_path() {
  local slug="${1:-}"
  grok_validate_slug "$slug" || return 1
  local state_file
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1
  grok_state_get "$state_file" worktree
}

cmd_base() {
  local slug="${1:-}"
  grok_validate_slug "$slug" || return 1
  local state_file
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1
  grok_state_get "$state_file" base_sha
}

cmd_run_id() {
  local slug="${1:-}"
  grok_validate_slug "$slug" || return 1
  local state_file
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1
  grok_state_get "$state_file" run_id
}

# grok's brand-new files are untracked, so a plain `git diff` misses them.
# Intent-to-add makes them visible to diff without staging any content.
cmd_sync() {
  local slug="${1:-}"
  grok_validate_slug "$slug" || return 1

  local state_file worktree
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1
  worktree="$(grok_state_get "$state_file" worktree)"

  if [[ ! -d "$worktree" ]]; then
    echo "Error: Worktree is missing: $worktree" >&2
    return 1
  fi

  git -C "$worktree" add --all --intent-to-add .
}

cmd_diff() {
  local slug="${1:-}"
  shift || true
  local stat_only=0

  while [[ $# -gt 0 ]]; do
    case "$1" in
    --stat)
      stat_only=1
      shift
      ;;
    *)
      echo "Error: Unknown option for diff: $1" >&2
      return 1
      ;;
    esac
  done

  grok_validate_slug "$slug" || return 1

  local state_file worktree base_sha
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1
  worktree="$(grok_state_get "$state_file" worktree)"
  base_sha="$(grok_state_get "$state_file" base_sha)"

  if [[ ! -d "$worktree" ]]; then
    echo "Error: Worktree is missing: $worktree" >&2
    return 1
  fi

  cmd_sync "$slug"

  if [[ "$stat_only" -eq 1 ]]; then
    git -C "$worktree" diff --stat "$base_sha"
  else
    git -C "$worktree" diff --binary "$base_sha"
  fi
}

cmd_status() {
  local slug="${1:-}"
  grok_validate_slug "$slug" || return 1

  local state_file
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1

  python3 - "$state_file" <<'PY'
import json
import sys

with open(sys.argv[1], encoding="utf-8") as handle:
    state = json.load(handle)

print(f"slug:      {state.get('slug', '?')}")
print(f"branch:    {state.get('branch', '?')}")
print(f"worktree:  {state.get('worktree', '?')}")
print(f"base:      {state.get('base_sha', '?')[:12]} (from {state.get('base_ref', '?')})")
print(f"run id:    {state.get('run_id', '(unrecorded)')}")
print(f"session:   {state.get('session_id', '(not started)')}")
print(f"cycles:    {state.get('cycle_count', 0)}")
print(f"landed:    {json.dumps(bool(state.get('landed', False)))}")

cycles = state.get("cycles") or []
total = sum(c.get("cost_usd", 0) or 0 for c in cycles)
if cycles:
    print(f"cost:      ${total:.4f} across {len(cycles)} cycle(s)")
    print("")
    for cycle in cycles:
        print(
            f"  cycle {cycle.get('cycle')}: {cycle.get('stop_reason')} "
            f"turns={cycle.get('turns')} ${cycle.get('cost_usd', 0):.4f} "
            f"-> {cycle.get('artifact', '')}"
        )
PY
}

cmd_land() {
  local slug="${1:-}"
  shift || true
  local dry_run=0

  while [[ $# -gt 0 ]]; do
    case "$1" in
    --dry-run)
      dry_run=1
      shift
      ;;
    *)
      echo "Error: Unknown option for land: $1" >&2
      return 1
      ;;
    esac
  done

  grok_validate_slug "$slug" || return 1

  local state_file worktree base_sha patch_file
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1
  worktree="$(grok_state_get "$state_file" worktree)"
  base_sha="$(grok_state_get "$state_file" base_sha)"

  if [[ ! -d "$worktree" ]]; then
    echo "Error: Worktree is missing: $worktree" >&2
    return 1
  fi

  cmd_sync "$slug"

  patch_file="$(grok_state_dir "$REPO_ROOT" "$slug")/landed.patch"
  git -C "$worktree" diff --binary "$base_sha" >"$patch_file"

  if [[ ! -s "$patch_file" ]]; then
    echo "Error: grok produced no changes. Nothing to land." >&2
    return 1
  fi

  # Plain `git apply` leaves the index alone, which is what we want: staging is
  # the orchestrator's job, through `git atomic commit`. Fall back to --3way
  # only when context has shifted, and say so, because --3way does stage.
  local apply_mode=""
  if git -C "$REPO_ROOT" apply --check "$patch_file" 2>/dev/null; then
    apply_mode="plain"
  elif git -C "$REPO_ROOT" apply --check --3way "$patch_file" 2>/dev/null; then
    apply_mode="3way"
  else
    echo "Error: grok's patch does not apply cleanly to the working tree." >&2
    echo "  Patch: $patch_file" >&2
    echo "  The main tree has probably moved since base ${base_sha:0:12}." >&2
    echo "  Rebase the task branch, or resolve by hand:" >&2
    echo "    git -C '$worktree' rebase $(git -C "$REPO_ROOT" rev-parse --abbrev-ref HEAD)" >&2
    return 1
  fi

  if [[ "$dry_run" -eq 1 ]]; then
    echo "Patch applies cleanly ($apply_mode). Files that would change:" >&2
    git -C "$REPO_ROOT" apply --numstat "$patch_file"
    return 0
  fi

  if [[ "$apply_mode" == "plain" ]]; then
    git -C "$REPO_ROOT" apply "$patch_file"
  else
    echo "Warning: applying with --3way; git will stage the merged result." >&2
    echo "  Review 'git status' before committing." >&2
    git -C "$REPO_ROOT" apply --3way "$patch_file"
  fi
  grok_state_set "$state_file" \
    "landed=true" \
    "landed_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
    "landed_patch=$patch_file"

  echo "Landed grok's changes into the working tree, unstaged." >&2
  echo "Commit them yourself with: git atomic commit" >&2
  git -C "$REPO_ROOT" apply --numstat "$patch_file"
}

cmd_remove() {
  local slug="${1:-}"
  shift || true
  local force=0
  local purge=0

  while [[ $# -gt 0 ]]; do
    case "$1" in
    --force)
      force=1
      shift
      ;;
    --purge)
      purge=1
      shift
      ;;
    *)
      echo "Error: Unknown option for remove: $1" >&2
      return 1
      ;;
    esac
  done

  grok_validate_slug "$slug" || return 1

  local state_file worktree branch landed
  state_file="$(grok_state_file "$REPO_ROOT" "$slug")"
  grok_require_state "$state_file" "$slug" || return 1
  worktree="$(grok_state_get "$state_file" worktree)"
  branch="$(grok_state_get "$state_file" branch)"
  landed="$(grok_state_get "$state_file" landed)"

  if [[ "$landed" != "true" && "$force" -ne 1 ]]; then
    echo "Error: Task '$slug' was never landed. Removing it discards grok's work." >&2
    echo "  Land it first:  grok-worktree.sh land $slug" >&2
    echo "  Or discard it:  grok-worktree.sh remove $slug --force" >&2
    return 1
  fi

  if [[ -d "$worktree" ]]; then
    git -C "$REPO_ROOT" worktree remove --force "$worktree"
  fi
  git -C "$REPO_ROOT" worktree prune

  if git -C "$REPO_ROOT" show-ref --verify --quiet "refs/heads/$branch"; then
    git -C "$REPO_ROOT" branch -D "$branch" >/dev/null
  fi

  if [[ "$purge" -eq 1 ]]; then
    local state_dir
    state_dir="$(grok_state_dir "$REPO_ROOT" "$slug")"
    if command -v trash >/dev/null 2>&1; then
      trash "$state_dir"
    else
      echo "Warning: 'trash' not found; leaving state directory in place." >&2
      echo "  $state_dir" >&2
    fi
  fi

  echo "Removed worktree and branch for '$slug'." >&2
}

cmd_list() {
  local base_dir="$REPO_ROOT/.agents/grok"

  if [[ ! -d "$base_dir" ]]; then
    echo "No grok tasks in this repository." >&2
    return 0
  fi

  local found=0
  local state_file slug landed cycles
  for state_file in "$base_dir"/*/state.json; do
    [[ -f "$state_file" ]] || continue
    found=1
    slug="$(grok_state_get "$state_file" slug)"
    landed="$(grok_state_get "$state_file" landed)"
    cycles="$(grok_state_get "$state_file" cycle_count)"
    printf '%-32s cycles=%-3s landed=%s\n' "$slug" "${cycles:-0}" "${landed:-false}"
  done

  if [[ "$found" -eq 0 ]]; then
    echo "No grok tasks in this repository." >&2
  fi
}

COMMAND="${1:-}"
shift || true

case "$COMMAND" in
create) cmd_create "$@" ;;
path) cmd_path "$@" ;;
base) cmd_base "$@" ;;
run-id) cmd_run_id "$@" ;;
sync) cmd_sync "$@" ;;
diff) cmd_diff "$@" ;;
status) cmd_status "$@" ;;
land) cmd_land "$@" ;;
remove) cmd_remove "$@" ;;
list) cmd_list "$@" ;;
-h | --help | help | "")
  usage
  ;;
*)
  echo "Error: Unknown command '$COMMAND'." >&2
  echo "" >&2
  usage >&2
  exit 1
  ;;
esac
