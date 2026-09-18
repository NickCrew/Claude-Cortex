#!/usr/bin/env bash
#
# grok-verify.sh: Collect independent evidence for one delegated grok worker.
#
# Usage:
#   grok-verify.sh --slug <slug> [--allow <path>]... [--check <command>]...
#
# Options:
#   --slug <slug>       Task slug created by grok-worktree.sh
#   --allow <path>      Allowed repository-relative file or directory prefix.
#                       Repeat for every owned path. A trailing slash marks a
#                       directory prefix. No --allow values disables scope checks.
#   --check <command>   Verification command to run in the worktree. Repeatable.
#   --allow-worker-code-execution
#                       Acknowledge that checks may execute worker-authored code.
#   --allow-empty       Permit a worker with no file changes (default: reject).
#
# Output:
#   Writes .agents/grok/<slug>/verification/evidence-cycle-<N>.md
#   Writes changed-files-cycle-<N>.txt and check-<N>-<M>.log beside it.
#   Prints the evidence report path to stdout only when every check passes.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source-path=SCRIPTDIR
# shellcheck source=./grok-common.sh
source "$SCRIPT_DIR/grok-common.sh"

REPO_ROOT="$(grok_repo_root)" || true
if [[ -z "${REPO_ROOT:-}" ]]; then
  echo "Error: Not inside a git repository." >&2
  exit 1
fi

SLUG=""
ALLOW_EMPTY=0
ALLOW_WORKER_CODE_EXECUTION=0
ALLOWED_PATHS=()
CHECK_COMMANDS=()

usage() {
  awk 'NR == 1 { next } /^#/ { sub(/^# ?/, ""); print; next } { exit }' "${BASH_SOURCE[0]}"
}

while [[ $# -gt 0 ]]; do
  case "$1" in
  --slug)
    if [[ $# -lt 2 ]]; then
      echo "Error: --slug requires a value." >&2
      usage >&2
      exit 1
    fi
    SLUG="$2"
    shift 2
    ;;
  --allow)
    if [[ $# -lt 2 ]]; then
      echo "Error: --allow requires a value." >&2
      usage >&2
      exit 1
    fi
    ALLOWED_PATHS+=("$2")
    shift 2
    ;;
  --check)
    if [[ $# -lt 2 ]]; then
      echo "Error: --check requires a value." >&2
      usage >&2
      exit 1
    fi
    CHECK_COMMANDS+=("$2")
    shift 2
    ;;
  --allow-worker-code-execution)
    ALLOW_WORKER_CODE_EXECUTION=1
    shift
    ;;
  --allow-empty)
    ALLOW_EMPTY=1
    shift
    ;;
  -h | --help)
    usage
    exit 0
    ;;
  *)
    echo "Error: Unknown option '$1'." >&2
    echo "" >&2
    usage >&2
    exit 1
    ;;
  esac
done

grok_validate_slug "$SLUG" || exit 1

STATE_FILE="$(grok_state_file "$REPO_ROOT" "$SLUG")"
STATE_DIR="$(grok_state_dir "$REPO_ROOT" "$SLUG")"
grok_require_state "$STATE_FILE" "$SLUG" || exit 1

WORKTREE="$(grok_state_get "$STATE_FILE" worktree)"
BASE_SHA="$(grok_state_get "$STATE_FILE" base_sha)"
CYCLE="$(grok_state_get "$STATE_FILE" cycle_count)"
CYCLE="${CYCLE:-0}"
LAST_STOP_REASON="$(grok_state_get "$STATE_FILE" last_stop_reason)"
RUN_ID="$(grok_state_get "$STATE_FILE" run_id)"

if [[ ! -d "$WORKTREE" ]]; then
  echo "Error: Worktree is missing: $WORKTREE" >&2
  exit 1
fi

if [[ "$CYCLE" -lt 1 || "$LAST_STOP_REASON" != "end_turn" ]]; then
  echo "Error: No completed Grok dispatch is available to verify." >&2
  echo "  cycle_count=$CYCLE last_stop_reason=${LAST_STOP_REASON:-unset}" >&2
  exit 1
fi

for allowed in ${ALLOWED_PATHS[@]+"${ALLOWED_PATHS[@]}"}; do
  if [[ -z "$allowed" || "$allowed" == /* || "$allowed" == ".." || "$allowed" == ../* || "$allowed" == */../* || "$allowed" == */.. ]]; then
    echo "Error: --allow must be a safe repository-relative path: '$allowed'" >&2
    exit 1
  fi
done

for command in ${CHECK_COMMANDS[@]+"${CHECK_COMMANDS[@]}"}; do
  if [[ -z "$command" ]]; then
    echo "Error: --check cannot be empty." >&2
    exit 1
  fi
done

if [[ "${#CHECK_COMMANDS[@]}" -gt 0 && "$ALLOW_WORKER_CODE_EXECUTION" -ne 1 ]]; then
  echo "Error: --check may execute code from the worker-controlled worktree." >&2
  echo "  Inspect the diff first, then pass --allow-worker-code-execution." >&2
  echo "  This acknowledgement does not sandbox the command." >&2
  exit 1
fi

if [[ "${#CHECK_COMMANDS[@]}" -gt 0 ]]; then
  echo "Warning: checks run on the host and may execute worker-authored code." >&2
  echo "  Use a project sandbox or disposable environment for untrusted code." >&2
fi

HEAD_SHA="$(git -C "$WORKTREE" rev-parse HEAD)"
if [[ "$HEAD_SHA" != "$BASE_SHA" ]]; then
  echo "Error: Worker committed or moved HEAD." >&2
  echo "  Expected base: $BASE_SHA" >&2
  echo "  Actual HEAD:   $HEAD_SHA" >&2
  exit 1
fi

if ! git -C "$WORKTREE" diff --cached --quiet "$BASE_SHA"; then
  echo "Error: Worker staged file content." >&2
  echo "  Grok must leave all changes unstaged for independent inspection." >&2
  exit 1
fi

"$SCRIPT_DIR/grok-worktree.sh" sync "$SLUG"

VERIFICATION_DIR="$STATE_DIR/verification"
REPORT_FILE="$VERIFICATION_DIR/evidence-cycle-$CYCLE.md"
CHANGED_FILE="$VERIFICATION_DIR/changed-files-cycle-$CYCLE.txt"
mkdir -p "$VERIFICATION_DIR"

git -C "$WORKTREE" diff --name-only "$BASE_SHA" >"$CHANGED_FILE"

if [[ ! -s "$CHANGED_FILE" && "$ALLOW_EMPTY" -ne 1 ]]; then
  echo "Error: grok produced no file changes to verify." >&2
  echo "  Changed-file evidence: $CHANGED_FILE" >&2
  exit 1
fi

collect_scope_failures() {
  SCOPE_FAILURES=()
  [[ "${#ALLOWED_PATHS[@]}" -gt 0 ]] || return 0

  while IFS= read -r changed; do
    [[ -n "$changed" ]] || continue
    matched=0
    for allowed in "${ALLOWED_PATHS[@]}"; do
      normalized="${allowed#./}"
      if [[ "$normalized" == */ ]]; then
        [[ "$changed" == "$normalized"* ]] && matched=1
      elif [[ "$changed" == "$normalized" ]]; then
        matched=1
      fi
    done
    [[ "$matched" -eq 1 ]] || SCOPE_FAILURES+=("$changed")
  done <"$CHANGED_FILE"
}

collect_scope_failures

{
  echo "# Grok worker evidence: $SLUG"
  echo ""
  echo "- Cycle: $CYCLE"
  echo "- Run ID: ${RUN_ID:-unrecorded}"
  echo "- Base SHA: $BASE_SHA"
  echo "- HEAD SHA: $HEAD_SHA"
  echo "- Worktree: $WORKTREE"
  if [[ "${#CHECK_COMMANDS[@]}" -gt 0 ]]; then
    echo "- Check isolation: host process in worker-controlled worktree (not sandboxed)"
  else
    echo "- Check isolation: no executable checks requested"
  fi
  echo ""
  echo "## Pre-check changed files"
  echo ""
  if [[ -s "$CHANGED_FILE" ]]; then
    while IFS= read -r changed; do
      printf -- "- \`%s\`\n" "$changed"
    done <"$CHANGED_FILE"
  else
    echo "- None"
  fi
  echo ""
  echo "## Pre-check scope"
  echo ""
  if [[ "${#ALLOWED_PATHS[@]}" -eq 0 ]]; then
    echo "Not enforced. No --allow paths were supplied."
  elif [[ "${#SCOPE_FAILURES[@]}" -eq 0 ]]; then
    echo "PASS"
  else
    echo "FAIL"
    for changed in "${SCOPE_FAILURES[@]}"; do
      printf -- "- Out of scope: \`%s\`\n" "$changed"
    done
  fi
  echo ""
  echo "## Independent checks"
  echo ""
} >"$REPORT_FILE"

FAILED=0
if [[ "${#SCOPE_FAILURES[@]}" -gt 0 ]]; then
  FAILED=1
fi

if [[ "$FAILED" -ne 0 && "${#CHECK_COMMANDS[@]}" -gt 0 ]]; then
  echo "Executable checks skipped because the pre-check scope failed." >>"$REPORT_FILE"
  git -C "$WORKTREE" diff --binary "$BASE_SHA" >"$VERIFICATION_DIR/diff-cycle-$CYCLE.patch"
  echo "Error: Independent verification failed before executable checks." >&2
  echo "  Evidence: $REPORT_FILE" >&2
  exit 1
fi

CHECK_NUMBER=0
for command in ${CHECK_COMMANDS[@]+"${CHECK_COMMANDS[@]}"}; do
  CHECK_NUMBER=$((CHECK_NUMBER + 1))
  LOG_FILE="$VERIFICATION_DIR/check-$CYCLE-$CHECK_NUMBER.log"
  set +e
  (cd "$WORKTREE" && bash -lc "$command") >"$LOG_FILE" 2>&1
  CHECK_EXIT=$?
  set -e

  {
    printf '### Check %d\n\n' "$CHECK_NUMBER"
    printf -- "- Command: \`%s\`\n" "$command"
    printf -- '- Exit code: %d\n' "$CHECK_EXIT"
    printf -- "- Log: \`%s\`\n\n" "$LOG_FILE"
  } >>"$REPORT_FILE"

  if [[ "$CHECK_EXIT" -ne 0 ]]; then
    FAILED=1
  fi
done

if [[ "${#CHECK_COMMANDS[@]}" -eq 0 ]]; then
  echo "No commands supplied. File and scope evidence only." >>"$REPORT_FILE"
fi

POST_HEAD_SHA="$(git -C "$WORKTREE" rev-parse HEAD)"
POST_HEAD_OK=1
POST_STAGE_OK=1
if [[ "$POST_HEAD_SHA" != "$BASE_SHA" ]]; then
  POST_HEAD_OK=0
  FAILED=1
fi
if ! git -C "$WORKTREE" diff --cached --quiet "$BASE_SHA"; then
  POST_STAGE_OK=0
  FAILED=1
fi

if [[ "$POST_HEAD_OK" -eq 1 && "$POST_STAGE_OK" -eq 1 ]]; then
  "$SCRIPT_DIR/grok-worktree.sh" sync "$SLUG"
  git -C "$WORKTREE" diff --name-only "$BASE_SHA" >"$CHANGED_FILE"
  collect_scope_failures
  if [[ "${#SCOPE_FAILURES[@]}" -gt 0 ]]; then
    FAILED=1
  fi
  if [[ ! -s "$CHANGED_FILE" && "$ALLOW_EMPTY" -ne 1 ]]; then
    FAILED=1
  fi
fi

{
  echo ""
  echo "## Post-check integrity"
  echo ""
  if [[ "$POST_HEAD_OK" -eq 1 ]]; then
    echo "- HEAD unchanged: PASS"
  else
    echo "- HEAD unchanged: FAIL (actual $POST_HEAD_SHA)"
  fi
  if [[ "$POST_STAGE_OK" -eq 1 ]]; then
    echo "- No staged file content: PASS"
  else
    echo "- No staged file content: FAIL"
  fi
  if [[ "$POST_HEAD_OK" -eq 1 && "$POST_STAGE_OK" -eq 1 ]]; then
    if [[ "${#ALLOWED_PATHS[@]}" -eq 0 ]]; then
      echo "- Final scope: not enforced"
    elif [[ "${#SCOPE_FAILURES[@]}" -eq 0 ]]; then
      echo "- Final scope: PASS"
    else
      echo "- Final scope: FAIL"
      for changed in "${SCOPE_FAILURES[@]}"; do
        printf -- "  - Out of scope: \`%s\`\n" "$changed"
      done
    fi
  else
    echo "- Final scope: not evaluated because repository integrity failed"
    echo "- Final status:"
    git -C "$WORKTREE" status --short | sed 's/^/  - /'
  fi
} >>"$REPORT_FILE"

git -C "$WORKTREE" diff --binary "$BASE_SHA" >"$VERIFICATION_DIR/diff-cycle-$CYCLE.patch"

if [[ "$FAILED" -ne 0 ]]; then
  echo "Error: Independent verification failed." >&2
  echo "  Evidence: $REPORT_FILE" >&2
  exit 1
fi

printf '%s\n' "$REPORT_FILE"
