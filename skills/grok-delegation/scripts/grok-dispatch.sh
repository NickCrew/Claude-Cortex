#!/usr/bin/env bash
#
# grok-dispatch.sh — Run one headless grok cycle inside a delegated task's worktree.
#
# Cycle 1 starts a new grok session from the task spec. Every later cycle
# resumes that same session with review findings, so grok remediates with full
# memory of what it already built and why.
#
# Usage:
#   grok-dispatch.sh --slug <slug> --prompt-file <path> [options]
#
# Required:
#   --slug <slug>          Task slug created by grok-worktree.sh
#   --prompt-file <path>   Prompt for this cycle (the spec, or review findings)
#
# Options:
#   --model <id>           Model override (default: grok's configured default)
#   --effort <level>       Reasoning effort override
#   --max-turns <n>        Agent turn cap (default: 40)
#   --timeout <seconds>    Hard wall-clock cap (default: 1800)
#   --deny <rule>          Extra permission deny rule; repeatable
#   --no-default-deny      Drop the built-in deny rules (not recommended)
#   --dry-run              Print the command that would run, then exit
#
# Output:
#   Writes .agents/grok/<slug>/cycle-<N>.md   grok's prose report
#   Writes .agents/grok/<slug>/cycle-<N>.json raw grok JSON envelope
#   Prints the cycle-<N>.md path to stdout on success.
#
# Environment:
#   GROK_DELEGATION_MODEL      Default --model
#   GROK_DELEGATION_EFFORT     Default --effort
#   GROK_DELEGATION_MAX_TURNS  Default --max-turns
#   GROK_DELEGATION_TIMEOUT    Default --timeout
#
# Verified CLI behavior this script depends on:
#   - --always-approve is required. --permission-mode acceptEdits alone ends the
#     run with stopReason "cancelled" and no edits applied.
#   - --deny rules are enforced even under --always-approve, so the built-in
#     deny list is a real guardrail rather than a suggestion.
#   - --sandbox <profile> hangs indefinitely in headless mode. Do not add it.
#     Isolation comes from the worktree instead.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
# shellcheck source=./grok-common.sh
source "$SCRIPT_DIR/grok-common.sh"

REPO_ROOT="$(grok_repo_root)" || true
if [[ -z "${REPO_ROOT:-}" ]]; then
  echo "Error: Not inside a git repository." >&2
  exit 1
fi

SLUG=""
PROMPT_FILE=""
MODEL="${GROK_DELEGATION_MODEL:-}"
EFFORT="${GROK_DELEGATION_EFFORT:-}"
MAX_TURNS="${GROK_DELEGATION_MAX_TURNS:-40}"
TIMEOUT_SECONDS="${GROK_DELEGATION_TIMEOUT:-1800}"
DRY_RUN=0
USE_DEFAULT_DENY=1
EXTRA_DENY=()

# grok inherits the user's global rules, but rules are advice and deny rules are
# enforcement. Keep history and remotes out of a delegated agent's reach: the
# orchestrator lands and commits the work through `git atomic commit`.
DEFAULT_DENY=(
  'Bash(git push:*)'
  'Bash(git commit:*)'
  'Bash(git add:*)'
  'Bash(git reset:*)'
  'Bash(git rebase:*)'
  'Bash(git worktree:*)'
  'Bash(git atomic:*)'
  'Bash(sudo:*)'
)

usage() {
  sed -n '2,40p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'
}

while [[ $# -gt 0 ]]; do
  case "$1" in
  --slug)
    shift
    SLUG="${1:-}"
    shift
    ;;
  --prompt-file)
    shift
    PROMPT_FILE="${1:-}"
    shift
    ;;
  --model)
    shift
    MODEL="${1:-}"
    shift
    ;;
  --effort)
    shift
    EFFORT="${1:-}"
    shift
    ;;
  --max-turns)
    shift
    MAX_TURNS="${1:-40}"
    shift
    ;;
  --timeout)
    shift
    TIMEOUT_SECONDS="${1:-1800}"
    shift
    ;;
  --deny)
    shift
    EXTRA_DENY+=("${1:-}")
    shift
    ;;
  --no-default-deny)
    USE_DEFAULT_DENY=0
    shift
    ;;
  --dry-run)
    DRY_RUN=1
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

if [[ -z "$PROMPT_FILE" ]]; then
  echo "Error: --prompt-file is required." >&2
  exit 1
fi

if [[ ! -f "$PROMPT_FILE" ]]; then
  echo "Error: Prompt file not found: $PROMPT_FILE" >&2
  exit 1
fi

# A whitespace-only file is non-zero length but is still no instruction. Catch
# it here rather than paying for a session that has nothing to act on.
if ! LC_ALL=C grep -q '[^[:space:]]' "$PROMPT_FILE" 2>/dev/null; then
  echo "Error: Prompt file is empty: $PROMPT_FILE" >&2
  exit 1
fi

STATE_FILE="$(grok_state_file "$REPO_ROOT" "$SLUG")"
STATE_DIR="$(grok_state_dir "$REPO_ROOT" "$SLUG")"
grok_require_state "$STATE_FILE" "$SLUG" || exit 1

WORKTREE="$(grok_state_get "$STATE_FILE" worktree)"
if [[ ! -d "$WORKTREE" ]]; then
  echo "Error: Worktree is missing: $WORKTREE" >&2
  echo "  Recreate it: grok-worktree.sh create $SLUG" >&2
  exit 1
fi

if ! command -v timeout >/dev/null 2>&1; then
  echo "Error: 'timeout' is not on PATH. Install coreutils." >&2
  exit 1
fi

SESSION_ID="$(grok_state_get "$STATE_FILE" session_id)"
RUN_ID="$(grok_state_get "$STATE_FILE" run_id)"
if [[ -z "$RUN_ID" ]]; then
  RUN_ID="${MODEL_WORKFLOW_RUN_ID:-$(python3 -c 'import uuid; print(uuid.uuid4())')}"
  grok_state_set "$STATE_FILE" "run_id=$RUN_ID"
fi
CYCLE_COUNT="$(grok_state_get "$STATE_FILE" cycle_count)"
if [[ "${CYCLE_COUNT:-0}" -ge 3 ]]; then
  grok_state_set "$STATE_FILE" \
    "circuit_breaker_fired=true" \
    "circuit_breaker_count=1" \
    "circuit_breaker_reason=max_cycles_exceeded" \
    "circuit_breaker_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "Error: Grok circuit breaker fired after 3 cycles." >&2
  echo "  Reason: max_cycles_exceeded" >&2
  echo "  Escalate, narrow the task, or start a new bounded run." >&2
  exit 1
fi
# No quotes inside $(( )): bash 5 strips them, bash 3.2 (the macOS system
# bash this runs under) treats them as part of the operand and dies with
# "syntax error: operand expected".
CYCLE=$((${CYCLE_COUNT:-0} + 1))

CYCLE_MD="$STATE_DIR/cycle-$CYCLE.md"
CYCLE_JSON="$STATE_DIR/cycle-$CYCLE.json"
CYCLE_STDERR="$STATE_DIR/cycle-$CYCLE.stderr.log"
mkdir -p "$STATE_DIR"

GROK_CMD=(grok --prompt-file "$PROMPT_FILE"
  --cwd "$WORKTREE"
  --always-approve
  --output-format json
  --max-turns "$MAX_TURNS"
)

if [[ -n "$SESSION_ID" ]]; then
  GROK_CMD+=(--resume "$SESSION_ID")
  MODE="resume"
else
  SESSION_ID="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  GROK_CMD+=(--session-id "$SESSION_ID")
  MODE="new"
fi

if [[ -n "$MODEL" ]]; then
  GROK_CMD+=(--model "$MODEL")
fi

if [[ -n "$EFFORT" ]]; then
  GROK_CMD+=(--reasoning-effort "$EFFORT")
fi

if [[ "$USE_DEFAULT_DENY" -eq 1 ]]; then
  for rule in "${DEFAULT_DENY[@]}"; do
    GROK_CMD+=(--deny "$rule")
  done
fi

for rule in ${EXTRA_DENY[@]+"${EXTRA_DENY[@]}"}; do
  [[ -n "$rule" ]] && GROK_CMD+=(--deny "$rule")
done

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "Mode:     $MODE (cycle $CYCLE)"
  echo "Session:  $SESSION_ID"
  echo "Worktree: $WORKTREE"
  echo "Command:  ${GROK_CMD[*]}"
  exit 0
fi

grok_require_cli || exit 1

echo "grok cycle $CYCLE ($MODE session ${SESSION_ID:0:8}) in $WORKTREE" >&2
echo "Prompt: $PROMPT_FILE ($(wc -c <"$PROMPT_FILE" | tr -d ' ') bytes)" >&2

START_EPOCH="$(date +%s)"
set +e
timeout "$TIMEOUT_SECONDS" "${GROK_CMD[@]}" >"$CYCLE_JSON" 2>"$CYCLE_STDERR"
GROK_EXIT=$?
set -e
ELAPSED=$(($(date +%s) - START_EPOCH))

if [[ "$GROK_EXIT" -eq 124 ]]; then
  echo "Error: grok exceeded the ${TIMEOUT_SECONDS}s timeout and was killed." >&2
  echo "  Raise --timeout, or split the task into smaller specs." >&2
  echo "  Partial output: $CYCLE_JSON" >&2
  exit 124
fi

if [[ "$GROK_EXIT" -ne 0 ]]; then
  echo "Error: grok exited $GROK_EXIT." >&2
  [[ -s "$CYCLE_STDERR" ]] && tail -20 "$CYCLE_STDERR" >&2
  exit "$GROK_EXIT"
fi

if [[ ! -s "$CYCLE_JSON" ]]; then
  echo "Error: grok produced no output envelope." >&2
  [[ -s "$CYCLE_STDERR" ]] && tail -20 "$CYCLE_STDERR" >&2
  exit 1
fi

# Split the JSON envelope into the prose report and a machine-readable summary
# the shell can consume. A non-"end_turn" stop reason means grok bailed early,
# so the diff is untrustworthy and the caller must not review it as finished work.
SUMMARY="$(
  python3 - "$CYCLE_JSON" "$CYCLE_MD" <<'PY'
import json
import sys

envelope_path, report_path = sys.argv[1], sys.argv[2]

try:
    with open(envelope_path, encoding="utf-8") as handle:
        envelope = json.load(handle)
except (OSError, ValueError) as exc:
    print(f"parse_error={exc}")
    raise SystemExit(3)

stop_reason = envelope.get("stopReason", "unknown")
text = envelope.get("text") or ""

with open(report_path, "w", encoding="utf-8") as handle:
    handle.write(text.rstrip() + "\n" if text.strip() else "(grok returned no prose report)\n")

usage = envelope.get("usage") or {}
print(f"stop_reason={stop_reason}")
print(f"session_id={envelope.get('sessionId', '')}")
print(f"turns={envelope.get('num_turns', 0)}")
print(f"cost_usd={envelope.get('total_cost_usd', 0)}")
print(f"total_tokens={usage.get('total_tokens', 0)}")
print(f"input_tokens={usage.get('input_tokens', '')}")
print(f"output_tokens={usage.get('output_tokens', '')}")
print(f"cache_read_tokens={usage.get('cache_read_tokens', usage.get('cached_input_tokens', ''))}")
print(f"cache_write_tokens={usage.get('cache_write_tokens', '')}")
print(
    "token_breakdown_status="
    + ("reported" if "input_tokens" in usage and "output_tokens" in usage else "unavailable")
)
print(f"model={envelope.get('model', '')}")
PY
)" || {
  echo "Error: Could not parse grok's JSON envelope: $CYCLE_JSON" >&2
  exit 1
}

STOP_REASON="$(printf '%s\n' "$SUMMARY" | sed -n 's/^stop_reason=//p')"
RETURNED_SESSION="$(printf '%s\n' "$SUMMARY" | sed -n 's/^session_id=//p')"
TURNS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^turns=//p')"
COST="$(printf '%s\n' "$SUMMARY" | sed -n 's/^cost_usd=//p')"
TOTAL_TOKENS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^total_tokens=//p')"
INPUT_TOKENS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^input_tokens=//p')"
OUTPUT_TOKENS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^output_tokens=//p')"
CACHE_READ_TOKENS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^cache_read_tokens=//p')"
CACHE_WRITE_TOKENS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^cache_write_tokens=//p')"
TOKEN_BREAKDOWN_STATUS="$(printf '%s\n' "$SUMMARY" | sed -n 's/^token_breakdown_status=//p')"
RETURNED_MODEL="$(printf '%s\n' "$SUMMARY" | sed -n 's/^model=//p')"

grok_state_append_cycle "$STATE_FILE" "$(
  python3 - "$CYCLE" "$STOP_REASON" "$TURNS" "$COST" "$TOTAL_TOKENS" "$CYCLE_MD" "$ELAPSED" "$PROMPT_FILE" "$RUN_ID" "${RETURNED_MODEL:-${MODEL:-provider-default-unresolved}}" "$INPUT_TOKENS" "$OUTPUT_TOKENS" "$CACHE_READ_TOKENS" "$CACHE_WRITE_TOKENS" "$TOKEN_BREAKDOWN_STATUS" <<'PY'
import json
import sys

(
    cycle,
    stop,
    turns,
    cost,
    tokens,
    artifact,
    elapsed,
    prompt,
    run_id,
    model,
    input_tokens,
    output_tokens,
    cache_read_tokens,
    cache_write_tokens,
    token_breakdown_status,
) = sys.argv[1:16]


def number(value, cast):
    try:
        return cast(value)
    except (TypeError, ValueError):
        return 0


def optional_number(value, cast):
    if value == "":
        return None
    return number(value, cast)


print(
    json.dumps(
        {
            "cycle": number(cycle, int),
            "stop_reason": stop,
            "turns": number(turns, int),
            "cost_usd": number(cost, float),
            "total_tokens": number(tokens, int),
            "elapsed_seconds": number(elapsed, int),
            "prompt_file": prompt,
            "artifact": artifact,
            "run_id": run_id,
            "provider": "grok",
            "model": model,
            "input_tokens": optional_number(input_tokens, int),
            "output_tokens": optional_number(output_tokens, int),
            "cache_read_tokens": optional_number(cache_read_tokens, int),
            "cache_write_tokens": optional_number(cache_write_tokens, int),
            "token_breakdown_status": token_breakdown_status,
        }
    )
)
PY
)"

grok_state_set "$STATE_FILE" \
  "session_id=${RETURNED_SESSION:-$SESSION_ID}" \
  "last_stop_reason=$STOP_REASON" \
  "updated_at=$(date -u +%Y-%m-%dT%H:%M:%SZ)"

if [[ "$STOP_REASON" != "end_turn" ]]; then
  echo "Error: grok stopped early with stopReason '$STOP_REASON'." >&2
  case "$STOP_REASON" in
  cancelled)
    echo "  A tool call was refused. Check the deny rules and the prompt." >&2
    ;;
  max_turns | max_tokens)
    echo "  grok ran out of budget. Raise --max-turns or narrow the spec." >&2
    ;;
  esac
  echo "  The worktree diff is incomplete. Do not review it as finished work." >&2
  echo "  Envelope: $CYCLE_JSON" >&2
  exit 1
fi

echo "grok finished cycle $CYCLE: $TURNS turns, \$$COST, ${ELAPSED}s" >&2
printf '%s\n' "$CYCLE_MD"
