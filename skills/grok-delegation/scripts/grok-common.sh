#!/usr/bin/env bash
#
# grok-common.sh — Shared helpers for the grok-delegation scripts.
#
# Source this from grok-worktree.sh and grok-dispatch.sh. It owns slug
# validation, path layout, and the per-task state file so the two scripts
# agree on where everything lives.
#
# Path layout (all relative to the repository root):
#   .grok-work/<slug>/            disposable git worktree, branch grok/<slug>
#   .agents/grok/<slug>/          durable task state and artifacts
#     state.json                  slug, branch, base sha, grok session id, cycles
#     spec.md                     the task spec handed to grok on cycle 1
#     cycle-<N>.md                grok's prose report for cycle N
#     cycle-<N>.json              raw grok --output-format json envelope
#     reviews/                    review artifacts from specialist-review.sh

# Always resolve the PRIMARY worktree, never a linked one. Called from inside
# .grok-work/<slug>, `git rev-parse --show-toplevel` would return the grok
# worktree and every state path would land in the wrong tree. --git-common-dir
# points at the shared .git directory, whose parent is the main checkout.
grok_repo_root() {
  local common_dir
  common_dir="$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)" || return 1
  [[ -n "$common_dir" ]] || return 1

  # A bare repository has no working tree to anchor state to.
  if [[ "$(git rev-parse --is-bare-repository 2>/dev/null)" == "true" ]]; then
    echo "Error: grok-delegation needs a working tree; this is a bare repository." >&2
    return 1
  fi

  # Subshell so resolving the root never moves the caller's CWD.
  (cd "$(dirname "$common_dir")" 2>/dev/null && pwd -P)
}

# Slugs name a branch, a directory, and a state path. Keep them boring.
grok_validate_slug() {
  local slug="${1:-}"

  if [[ -z "$slug" ]]; then
    echo "Error: Missing task slug." >&2
    return 1
  fi

  if [[ ! "$slug" =~ ^[a-z0-9][a-z0-9-]{0,63}$ ]]; then
    echo "Error: Invalid slug '$slug'." >&2
    echo "  Slugs are lowercase alphanumerics and hyphens, 1-64 chars," >&2
    echo "  and must start with an alphanumeric. Example: fix-token-refresh" >&2
    return 1
  fi

  return 0
}

grok_worktree_path() {
  printf '%s/.grok-work/%s\n' "$1" "$2"
}

grok_branch_name() {
  printf 'grok/%s\n' "$1"
}

grok_state_dir() {
  printf '%s/.agents/grok/%s\n' "$1" "$2"
}

grok_state_file() {
  printf '%s/.agents/grok/%s/state.json\n' "$1" "$2"
}

# Read one top-level key out of state.json. Prints an empty string when the
# file or the key is missing, so callers can test with [[ -z ... ]].
grok_state_get() {
  local state_file="$1"
  local key="$2"

  [[ -f "$state_file" ]] || return 0

  python3 - "$state_file" "$key" <<'PY'
import json
import sys

path, key = sys.argv[1], sys.argv[2]
try:
    with open(path, encoding="utf-8") as handle:
        state = json.load(handle)
except (OSError, ValueError):
    sys.exit(0)

value = state.get(key)
if value is None:
    sys.exit(0)
# Booleans and containers round-trip as JSON so shell comparisons see
# "true"/"false" rather than Python's "True"/"False".
if isinstance(value, (bool, dict, list)):
    print(json.dumps(value))
else:
    print(value)
PY
}

# Set one or more top-level key=value pairs, creating the file if needed.
# Values are stored as strings unless they parse as JSON scalars.
grok_state_set() {
  local state_file="$1"
  shift

  mkdir -p "$(dirname "$state_file")"

  python3 - "$state_file" "$@" <<'PY'
import json
import os
import sys

path = sys.argv[1]
pairs = sys.argv[2:]

state = {}
if os.path.exists(path):
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        state = {}

for pair in pairs:
    key, _, raw = pair.partition("=")
    try:
        state[key] = json.loads(raw)
    except ValueError:
        state[key] = raw

with open(path, "w", encoding="utf-8") as handle:
    json.dump(state, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
}

# Append a cycle record to state.json's "cycles" array.
grok_state_append_cycle() {
  local state_file="$1"
  local cycle_json="$2"

  mkdir -p "$(dirname "$state_file")"

  python3 - "$state_file" "$cycle_json" <<'PY'
import json
import os
import sys

path, cycle_raw = sys.argv[1], sys.argv[2]

state = {}
if os.path.exists(path):
    try:
        with open(path, encoding="utf-8") as handle:
            state = json.load(handle)
    except (OSError, ValueError):
        state = {}

cycles = state.get("cycles")
if not isinstance(cycles, list):
    cycles = []
cycles.append(json.loads(cycle_raw))
state["cycles"] = cycles
state["cycle_count"] = len(cycles)

with open(path, "w", encoding="utf-8") as handle:
    json.dump(state, handle, indent=2, sort_keys=True)
    handle.write("\n")
PY
}

grok_require_state() {
  local state_file="$1"
  local slug="$2"

  if [[ ! -f "$state_file" ]]; then
    echo "Error: No grok task state for slug '$slug'." >&2
    echo "  Expected: $state_file" >&2
    echo "  Run 'grok-worktree.sh create $slug' first." >&2
    return 1
  fi

  return 0
}

# grok stores OAuth credentials under ~/.grok. 'grok models' is the cheapest
# call that reports login state without starting a session.
grok_require_cli() {
  if ! command -v grok >/dev/null 2>&1; then
    echo "Error: The 'grok' CLI is not on PATH." >&2
    echo "  Install it, then run 'grok login'." >&2
    return 1
  fi

  local models_output
  models_output="$(grok models 2>&1)" || {
    echo "Error: 'grok models' failed. The CLI may not be authenticated." >&2
    printf '%s\n' "$models_output" >&2
    return 1
  }

  if ! printf '%s' "$models_output" | grep -qi "logged in"; then
    echo "Error: The 'grok' CLI is not authenticated. Run 'grok login'." >&2
    return 1
  fi

  return 0
}
