#!/usr/bin/env bash
#
# specialist-review.sh — Invoke a multi-perspective specialist review via Claude/Gemini/Codex CLI
#
# Usage:
#   specialist-review.sh [options] [-- path...]
#   specialist-review.sh <diff-file> [--output <dir>]
#   cat changes.diff | specialist-review.sh - [--output <dir>]
#
# Options:
#   --git [base-ref]       Diff against base-ref (default: HEAD~1)
#   --output <dir>         Output directory (default: .cortex/reviews)
#   --prior-review <file>  Include previous review output for continuity across cycles
#   --provider <name>      auto (default), claude, or codex (gemini: deprecated)
#   --jumbo                Bypass the diff-size guard for a single run. Use only
#                          after the default abort forced you to consider splitting
#                          and you determined the change cannot be decomposed.
#   -- path...             Limit git diff to these paths (passed to git diff)
#
# Examples:
#   # Review current changes vs last commit
#   specialist-review.sh --git
#
#   # Review only files you touched
#   specialist-review.sh --git -- src/parser/ src/auth.rs
#
#   # Review changes since a specific ref, scoped to a directory
#   specialist-review.sh --git origin/main -- claude_ctx_py/
#
#   # Pipe a diff in
#   git diff HEAD~3..HEAD -- src/ | specialist-review.sh -
#
#   # Review a diff file
#   specialist-review.sh /tmp/changes.diff
#
# Output:
#   Writes review to <output-dir>/review-<timestamp>.md
#   Prints the output file path to stdout on success.
#
# Environment:
#   AGENT_LOOPS_LLM_PROVIDER          Default provider: auto|claude|codex
#   SPECIALIST_REVIEW_PROVIDER        Override provider for this script only
#   CLAUDE_MODEL                      Claude model override (default: sonnet)
#   GEMINI_MODEL                      Gemini model override
#   CODEX_MODEL                       Codex model override (default: gpt-5.6-sol)
#   CLAUDE_EFFORT                     Claude effort override
#   CODEX_EFFORT                      Codex reasoning effort override
#   AGENT_LOOPS_CLAUDE_SAFE_MODE      Set to 0 to drop --safe-mode from Claude runs
#   AGENT_LOOPS_CLAUDE_TOOLS          Claude built-in tools (default: none)
#   AGENT_LOOPS_SECONDARY_PROVIDER    Optional second reviewer: claude|gemini|codex
#   AGENT_LOOPS_SECONDARY_MODEL       Optional model for the second reviewer
#   AGENT_LOOPS_SECONDARY_EFFORT      Optional effort for the second reviewer
#   SPECIALIST_REVIEW_SECONDARY_*     Per-script secondary provider/model/effort overrides

set -euo pipefail

# Resolve physical paths to handle symlink invocation (e.g. ~/.codex/skills/...)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
SKILL_DIR="$(cd "$(dirname "$SCRIPT_DIR")" && pwd -P)"
source "$SCRIPT_DIR/review-provider.sh"

PROMPT_TEMPLATE="$SKILL_DIR/references/review-prompt.md"
PERSPECTIVE_CATALOG="$SKILL_DIR/references/perspective-catalog.md"
VALIDATOR="$SCRIPT_DIR/validate-review-contract.py"
ANNOTATOR="$SCRIPT_DIR/annotate-review-artifact.py"
METRICS="$SCRIPT_DIR/loop-metrics.py"

# Find repo root from caller's CWD (not SKILL_DIR, which follows symlinks
# to the skill's physical location — likely a different repo).
REPO_ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || {
  echo "Error: Not inside a git repository. Run this from within the repo you want to review." >&2
  exit 1
}

create_temp_markdown() {
  local prefix="$1"
  local base_path=""
  base_path="$(mktemp "${prefix}.XXXXXX")"
  local markdown_path="${base_path}.md"
  mv "$base_path" "$markdown_path"
  printf '%s\n' "$markdown_path"
}

# --- Argument parsing ---

DIFF_SOURCE="--git"
OUTPUT_DIR="$REPO_ROOT/.cortex/reviews"
BASE_REF="HEAD~1"
CONTEXT_LINES="${REVIEW_CONTEXT:-15}"
PRIOR_REVIEW_FILE=""
PATH_FILTERS=()
REQUESTED_PROVIDER="${SPECIALIST_REVIEW_PROVIDER:-${AGENT_LOOPS_LLM_PROVIDER:-auto}}"
SECONDARY_PROVIDER="${SPECIALIST_REVIEW_SECONDARY_PROVIDER:-${AGENT_LOOPS_SECONDARY_PROVIDER:-}}"
SECONDARY_MODEL="${SPECIALIST_REVIEW_SECONDARY_MODEL:-${AGENT_LOOPS_SECONDARY_MODEL:-}}"
SECONDARY_EFFORT="$(review_provider_secondary_effort "${SPECIALIST_REVIEW_SECONDARY_EFFORT:-}")"
JUMBO="${AGENT_LOOPS_JUMBO:-0}"

while [[ $# -gt 0 ]]; do
  case "$1" in
  --git)
    DIFF_SOURCE="--git"
    shift
    # Next arg is base-ref if it doesn't start with -- or -
    if [[ $# -gt 0 && ! "$1" =~ ^- ]]; then
      BASE_REF="$1"
      shift
    fi
    ;;
  --prior-review)
    shift
    PRIOR_REVIEW_FILE="${1:-}"
    if [[ -z "$PRIOR_REVIEW_FILE" || ! -f "$PRIOR_REVIEW_FILE" ]]; then
      echo "Error: --prior-review requires a valid file path" >&2
      exit 1
    fi
    shift
    ;;
  --output)
    shift
    OUTPUT_DIR="${1:-$REPO_ROOT/.cortex/reviews}"
    shift
    ;;
  --provider)
    shift
    REQUESTED_PROVIDER="${1:-}"
    if [[ -z "$REQUESTED_PROVIDER" ]]; then
      echo "Error: --provider requires auto, claude, or codex (gemini is deprecated)" >&2
      exit 1
    fi
    shift
    ;;
  --jumbo)
    JUMBO=1
    shift
    ;;
  --)
    shift
    PATH_FILTERS=("$@")
    break
    ;;
  -)
    DIFF_SOURCE="-"
    shift
    ;;
  *)
    # Positional: treat as diff file
    DIFF_SOURCE="$1"
    shift
    ;;
  esac
done

# --- Reject test files in path filters ---
# specialist-review is for source files only. Test files belong in Loop 2
# via diff-test-audit.sh.
if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
  TEST_FILES=()
  for pf in "${PATH_FILTERS[@]}"; do
    if [[ "$pf" =~ \.(test|spec)\. ]] || [[ "$pf" =~ /__tests__/ ]]; then
      TEST_FILES+=("$pf")
    fi
  done
  if [[ ${#TEST_FILES[@]} -gt 0 ]]; then
    echo "Error: Test files detected in path filter — specialist-review is for source files only." >&2
    echo "  Move these to Loop 2 (diff-test-audit.sh):" >&2
    for tf in "${TEST_FILES[@]}"; do
      echo "    $tf" >&2
    done
    exit 1
  fi
fi

# --- Resolve diff content ---

DIFF_FILE=$(mktemp /tmp/specialist-review-diff.XXXXXX)
PROMPT_FILE=$(mktemp /tmp/specialist-review-prompt.XXXXXX)
CURRENT_FILES_FILE=$(mktemp /tmp/specialist-review-current.XXXXXX)
USAGE_FILE=$(mktemp /tmp/specialist-review-usage.XXXXXX)
_HEARTBEAT_PID=""
trap '[[ -n "$_HEARTBEAT_PID" ]] && kill "$_HEARTBEAT_PID" 2>/dev/null; rm -f "$DIFF_FILE" "$PROMPT_FILE" "$CURRENT_FILES_FILE" "$USAGE_FILE"' EXIT

if [[ "$DIFF_SOURCE" == "--git" ]]; then
  # Capture ALL changes vs base-ref: committed + staged + unstaged.
  # In a monorepo agents often have uncommitted work, so HEAD~1..HEAD alone
  # misses the code that actually needs review.
  GIT_DIFF_ARGS=("$BASE_REF")
  if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
    GIT_DIFF_ARGS+=(-- "${PATH_FILTERS[@]}")
  fi
  if ! git diff -U"$CONTEXT_LINES" "${GIT_DIFF_ARGS[@]}" >"$DIFF_FILE" 2>/dev/null; then
    # Fallback: staged + unstaged only (base-ref may not exist)
    if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
      git diff -U"$CONTEXT_LINES" HEAD -- "${PATH_FILTERS[@]}" >"$DIFF_FILE" 2>/dev/null || \
        git diff -U"$CONTEXT_LINES" -- "${PATH_FILTERS[@]}" >"$DIFF_FILE"
    else
      git diff -U"$CONTEXT_LINES" HEAD >"$DIFF_FILE" 2>/dev/null || \
        git diff -U"$CONTEXT_LINES" >"$DIFF_FILE"
    fi
  fi

  # Append untracked files as synthetic diffs so new files get reviewed too.
  # git diff only covers tracked files; brand-new files are invisible until staged.
  UNTRACKED_ARGS=(--others --exclude-standard)
  if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
    UNTRACKED_ARGS+=(-- "${PATH_FILTERS[@]}")
  fi
  while IFS= read -r ufile; do
    [[ -z "$ufile" ]] && continue
    printf '\ndiff --git a/%s b/%s\nnew file mode 100644\n--- /dev/null\n+++ b/%s\n' "$ufile" "$ufile" "$ufile" >>"$DIFF_FILE"
    # Generate +line hunks from file content
    line_count=$(wc -l <"$ufile" | tr -d ' ')
    printf '@@ -0,0 +1,%s @@\n' "$line_count" >>"$DIFF_FILE"
    LC_ALL=C sed 's/^/+/' "$ufile" >>"$DIFF_FILE"
  done < <(git ls-files "${UNTRACKED_ARGS[@]}" 2>/dev/null || true)
elif [[ "$DIFF_SOURCE" == "-" ]]; then
  cat >"$DIFF_FILE"
else
  if [[ ! -f "$DIFF_SOURCE" ]]; then
    echo "Error: Diff file not found: $DIFF_SOURCE" >&2
    exit 1
  fi
  cp "$DIFF_SOURCE" "$DIFF_FILE"
fi

if [[ ! -s "$DIFF_FILE" ]]; then
  echo "Error: Diff is empty. Nothing to review." >&2
  exit 1
fi

# Include the complete post-change state of every file in the scoped Git diff.
# This is especially important on remediation cycles, where a patch fragment and
# prior artifact are not enough to verify the fix in its current context.
if [[ "$DIFF_SOURCE" == "--git" ]]; then
  CURRENT_PATHS=()
  NAME_ONLY_ARGS=("$BASE_REF")
  if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
    NAME_ONLY_ARGS+=(-- "${PATH_FILTERS[@]}")
  fi
  _current_tracked_paths() {
    if git diff --name-only -z "${NAME_ONLY_ARGS[@]}" 2>/dev/null; then
      return 0
    fi
    if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
      git diff --name-only -z HEAD -- "${PATH_FILTERS[@]}" 2>/dev/null || \
        git diff --name-only -z -- "${PATH_FILTERS[@]}" 2>/dev/null || true
    else
      git diff --name-only -z HEAD 2>/dev/null || \
        git diff --name-only -z 2>/dev/null || true
    fi
  }
  while IFS= read -r -d '' current_path; do
    CURRENT_PATHS+=("$current_path")
  done < <(_current_tracked_paths)

  UNTRACKED_CURRENT_ARGS=(--others --exclude-standard -z)
  if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
    UNTRACKED_CURRENT_ARGS+=(-- "${PATH_FILTERS[@]}")
  fi
  while IFS= read -r -d '' current_path; do
    CURRENT_PATHS+=("$current_path")
  done < <(git ls-files "${UNTRACKED_CURRENT_ARGS[@]}" 2>/dev/null || true)

  if [[ ${#CURRENT_PATHS[@]} -gt 0 ]]; then
    printf '%s\n' "${CURRENT_PATHS[@]}" | awk '!seen[$0]++' | while IFS= read -r current_path; do
      [[ -f "$REPO_ROOT/$current_path" ]] || continue
      printf '### FILE: %s\n\n```text\n' "$current_path" >>"$CURRENT_FILES_FILE"
      if [[ ! -s "$REPO_ROOT/$current_path" ]] || LC_ALL=C grep -Iq . "$REPO_ROOT/$current_path"; then
        cat "$REPO_ROOT/$current_path" >>"$CURRENT_FILES_FILE"
      else
        printf '[binary file omitted]\n' >>"$CURRENT_FILES_FILE"
      fi
      printf '\n```\n\n' >>"$CURRENT_FILES_FILE"
    done
  fi
fi

if [[ ! -s "$CURRENT_FILES_FILE" ]]; then
  printf '%s\n' '_Complete current files unavailable for this non-git diff source._' >"$CURRENT_FILES_FILE"
fi

# --- Prepare output ---

if ! mkdir -p "$OUTPUT_DIR" 2>/dev/null; then
  echo "Error: Cannot create output directory: $OUTPUT_DIR" >&2
  echo "Check permissions or use --output <dir> to specify an alternative." >&2
  exit 1
fi
TIMESTAMP=$(date +%Y%m%d-%H%M%S)
OUTPUT_FILE="$OUTPUT_DIR/review-$TIMESTAMP.md"

# --- Build the prompt ---

DIFF_LINES=$(wc -l <"$DIFF_FILE" | tr -d ' ')

# Enforce a soft size limit. The default is tuned for what a single provider
# pass can review reliably, but modern provider context windows can absorb
# more when a change legitimately cannot be split. The guard intentionally
# aborts on the first oversized run to force a splitting decision — pass
# --jumbo on retry if you determine the change is cohesive and cannot be
# decomposed. AGENT_LOOPS_ALLOW_TRUNCATION=1 still truncates (legacy).
MAX_LINES="${AGENT_LOOPS_MAX_DIFF_LINES:-3000}"
if [[ "$DIFF_LINES" -gt "$MAX_LINES" ]]; then
  if [[ "$JUMBO" == "1" ]]; then
    echo "Jumbo mode: bypassing size guard ($DIFF_LINES lines > $MAX_LINES limit)." >&2
    echo "  The full diff will be sent to the reviewer. Verify the chosen provider's" >&2
    echo "  context window is large enough (Claude Opus/Sonnet, Gemini 2.5 Pro, GPT-5.6 Sol all fit)." >&2
  elif [[ "${AGENT_LOOPS_ALLOW_TRUNCATION:-0}" == "1" ]]; then
    echo "Warning: Diff is $DIFF_LINES lines. Truncating to $MAX_LINES (AGENT_LOOPS_ALLOW_TRUNCATION=1)." >&2
    TRUNCATED_FILE=$(mktemp /tmp/specialist-review-trunc.XXXXXX)
    head -n "$MAX_LINES" "$DIFF_FILE" >"$TRUNCATED_FILE"
    printf '\n... [TRUNCATED: %s total lines, showing first %s] ...\n' "$DIFF_LINES" "$MAX_LINES" >>"$TRUNCATED_FILE"
    mv "$TRUNCATED_FILE" "$DIFF_FILE"
  else
    cat >&2 <<EOF
Error: Diff is $DIFF_LINES lines (limit: $MAX_LINES). Review aborted on first try.

This abort is deliberate: before a large diff goes to the reviewer you should
consider whether it can be split. A smaller, scoped review catches more real
issues and produces a less noisy report.

STEP 1 — Can you split? Try the options below first:

  1. By path filter — scope each review to a subset of the tree:
       specialist-review.sh --git $BASE_REF -- path/to/module1
       specialist-review.sh --git $BASE_REF -- path/to/module2

  2. By ref range — review each commit (or commit pair) separately:
       specialist-review.sh --git HEAD~3
       specialist-review.sh --git HEAD~2
       specialist-review.sh --git HEAD~1

  3. By logical scope — if the change bundles unrelated concerns (bug fix
     + feature, refactor + behavior change), split the branch first. See
     "When to Split" in skills/agent-loops/SKILL.md.

  Reduce diff context with REVIEW_CONTEXT=<n> (currently $CONTEXT_LINES) only
  if the signal-to-noise ratio is the problem, not the scope.

STEP 2 — If the change genuinely cannot be decomposed (cohesive refactor,
single-commit feature that only makes sense reviewed together, generated
code), rerun with --jumbo to bypass the size guard for this invocation:

    specialist-review.sh --jumbo --git $BASE_REF -- <paths>

--jumbo sends the FULL diff to the reviewer (no truncation). You are opting
into a single large-context review; modern providers' context windows can
handle it, but the review is harder for the model to do well — use --jumbo
as a deliberate choice, not a default.

Legacy: AGENT_LOOPS_ALLOW_TRUNCATION=1 still truncates silently (worse than
--jumbo in nearly every case; kept for backward compatibility).
EOF
    exit 1
  fi
fi

# Inline the perspective catalog, complete current files, scoped diff, and prior
# review into the prompt.
python3 -c "
import sys
with open(sys.argv[1], 'r') as f:
    template = f.read()
with open(sys.argv[2], 'r') as f:
    catalog = f.read()
with open(sys.argv[3], 'r') as f:
    diff = f.read()
with open(sys.argv[6], 'r') as f:
    current_files = f.read()
prior = '_No prior review — this is the first review cycle._'
if len(sys.argv) > 5 and sys.argv[5]:
    with open(sys.argv[5], 'r') as f:
        prior = f.read()
result = template.replace('{{PERSPECTIVE_CATALOG}}', catalog) \
                 .replace('{{DIFF_CONTENT}}', diff) \
                 .replace('{{CURRENT_FILES}}', current_files) \
                 .replace('{{PRIOR_REVIEW}}', prior)
with open(sys.argv[4], 'w') as f:
    f.write(result)
" "$PROMPT_TEMPLATE" "$PERSPECTIVE_CATALOG" "$DIFF_FILE" "$PROMPT_FILE" "$PRIOR_REVIEW_FILE" "$CURRENT_FILES_FILE"

# --- Invoke provider CLI ---

# Environment variables:
#   AGENT_LOOPS_LLM_PROVIDER   — Default provider selection: auto|claude|codex
#   AGENT_LOOPS_SELF_PROVIDER  — Current agent provider for self-last auto ordering
#                                 (auto-detects Codex/Gemini/Claude when session markers exist)
#   SPECIALIST_REVIEW_PROVIDER — Override provider selection for this script only
#   CLAUDE_TIMEOUT            — Max seconds for Claude CLI (default: 300)
#   GEMINI_TIMEOUT            — Max seconds for Gemini CLI (default: 300)
#   CODEX_TIMEOUT             — Max seconds for Codex CLI (default: 300)
#   CLAUDE_MAX_BUDGET         — Max USD budget per Claude invocation (default: 2.00)
#   CLAUDE_MODEL              - Optional Claude model override
#   GEMINI_MODEL              - Optional Gemini model override
#   CODEX_MODEL               - Codex model override (default: gpt-5.6-sol)
#   CLAUDE_EFFORT             - Optional Claude effort override
#   CODEX_EFFORT              - Optional Codex reasoning effort override
#   AGENT_LOOPS_CLAUDE_SAFE_MODE - Set to 0 to drop --safe-mode from Claude runs
#   AGENT_LOOPS_CLAUDE_TOOLS  - Claude built-in tools, comma separated (default: none)
#   REVIEW_CONTEXT            - Lines of diff context, passed as -U<n> to git diff (default: 15)
DEFAULT_TIMEOUT=300

PROMPT_SIZE=$(wc -c <"$PROMPT_FILE" | tr -d ' ')
echo "Starting specialist review ($DIFF_LINES lines, prompt ${PROMPT_SIZE} bytes)..." >&2
echo "Output: $OUTPUT_FILE" >&2
echo "Requested provider: $REQUESTED_PROVIDER" >&2
if [[ -n "$SECONDARY_PROVIDER" && "$SECONDARY_PROVIDER" != "none" && "$SECONDARY_PROVIDER" != "off" && "$SECONDARY_PROVIDER" != "0" ]]; then
  echo "Secondary provider: $SECONDARY_PROVIDER" >&2
  if [[ -n "$SECONDARY_MODEL" ]]; then
    echo "Secondary model override: $SECONDARY_MODEL" >&2
  fi
  if [[ -n "$SECONDARY_EFFORT" ]]; then
    echo "Secondary effort override: $SECONDARY_EFFORT" >&2
  fi
fi

# --- Pre-flight checks ---

if [[ ! -s "$PROMPT_FILE" ]]; then
  echo "Error: Prompt file is empty after template substitution." >&2
  echo "Check that $PROMPT_TEMPLATE and $PERSPECTIVE_CATALOG exist." >&2
  exit 1
fi

SELF_PROVIDER="$(review_provider_detect_self)"
PROVIDER_CANDIDATES="$(review_provider_candidates "$REQUESTED_PROVIDER" "$SELF_PROVIDER")" || exit 1
PROVIDERS=()
while IFS= read -r provider || [[ -n "$provider" ]]; do
  [[ -n "$provider" ]] && PROVIDERS+=("$provider")
done <<<"$PROVIDER_CANDIDATES"
if [[ ${#PROVIDERS[@]} -eq 0 ]]; then
  echo "Error: no provider candidates resolved from '$REQUESTED_PROVIDER'." >&2
  exit 1
fi

if [[ "$REQUESTED_PROVIDER" == "auto" ]]; then
  if [[ -n "$SELF_PROVIDER" ]]; then
    echo "Self provider: $SELF_PROVIDER (kept last in auto order)" >&2
  else
    echo "Self provider: unknown (set AGENT_LOOPS_SELF_PROVIDER=claude|gemini|codex to keep same-model reviews last)" >&2
  fi
  echo "Auto provider order: ${PROVIDERS[*]}" >&2
fi

if ! command -v python3 >/dev/null 2>&1; then
  echo "Error: python3 is required for review artifact validation and synthesis." >&2
  exit 1
fi

HEAD_COMMIT="$(git rev-parse HEAD 2>/dev/null || printf '%s' '(not available)')"
if [[ "$DIFF_SOURCE" == "--git" ]]; then
  BASE_COMMIT="$(git rev-parse "${BASE_REF}^{commit}" 2>/dev/null || printf '%s' "$BASE_REF (unresolved)")"
else
  BASE_COMMIT="(external diff source: $DIFF_SOURCE)"
fi
if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
  PATH_FILTER_LABEL="${PATH_FILTERS[*]}"
else
  PATH_FILTER_LABEL="(unscoped)"
fi
if [[ -n "$PRIOR_REVIEW_FILE" ]]; then
  DISPOSITION_LABEL="remediation review against $PRIOR_REVIEW_FILE; current dispositions are in Findings"
else
  DISPOSITION_LABEL="initial review; all reported findings are new"
fi

# Append one row to the durable usage ledger. Never fail the review over
# bookkeeping: a broken or absent metrics script is not a review failure.
_record_loop_metrics() {
  local status="$1"
  local provider="$2"
  local artifact="${3:-}"
  local role="${4:-primary}"
  local model_override="${5:-}"
  local effort_override="${6:-}"

  [[ "${AGENT_LOOPS_METRICS:-1}" == "0" ]] && return 0
  [[ -f "$METRICS" ]] || return 0

  local -a metric_args=(python3 "$METRICS" record
    --loop code-review
    --role "$role"
    --provider "$provider"
    --status "$status"
    --duration "${ELAPSED:-0}"
    --prompt-bytes "${PROMPT_SIZE:-0}"
  )
  local model effort
  model="$(review_provider_model "$provider" "$model_override")"
  effort="$(review_provider_effort "$provider" "$effort_override")"
  [[ -n "$model" ]] && metric_args+=(--model "$model")
  [[ -n "$effort" ]] && metric_args+=(--effort "$effort")
  [[ -s "$USAGE_FILE" ]] && metric_args+=(--usage-file "$USAGE_FILE")
  [[ -n "$artifact" && -f "$artifact" ]] && metric_args+=(--artifact "$artifact")

  "${metric_args[@]}" >/dev/null 2>&1 || true
}

_annotate_review_artifact() {
  local artifact="$1"
  local provider="$2"
  local model_override="${3:-}"
  local effort_override="${4:-}"
  local model effort dispositions
  model="$(review_provider_model "$provider" "$model_override")"
  effort="$(review_provider_effort "$provider" "$effort_override")"
  dispositions="$(sed -n 's/^\*\*Finding dispositions:\*\*[[:space:]]*//p' "$artifact" | head -1)"
  [[ -n "$model" ]] || model="(provider default)"
  [[ -n "$effort" ]] || effort="(provider default)"
  [[ -n "$dispositions" ]] || dispositions="$DISPOSITION_LABEL"
  python3 "$ANNOTATOR" code-review "$artifact" \
    --model "$provider/$model" \
    --effort "$effort" \
    --base "$BASE_COMMIT" \
    --head "$HEAD_COMMIT" \
    --path-filter "$PATH_FILTER_LABEL" \
    --dispositions "$dispositions"
}

if [[ -n "$SECONDARY_PROVIDER" && "$SECONDARY_PROVIDER" != "none" && "$SECONDARY_PROVIDER" != "off" && "$SECONDARY_PROVIDER" != "0" ]]; then
  if ! review_provider_is_available "$SECONDARY_PROVIDER"; then
    echo "Error: Secondary provider '$SECONDARY_PROVIDER' is not available in PATH." >&2
    exit 1
  fi
fi

# Emit a structured failure summary to stdout so the calling agent can report
# diagnostics.  Stderr logs and partial outputs use the timestamped naming
# convention so we can glob for them without tracking state during the loop.
_emit_failure_summary() {
  local reason="${1:-unknown}"
  echo ""
  echo "[REVIEW FAILED] $reason"
  echo "Prompt size: ${PROMPT_SIZE} bytes"
  echo "Diff lines:  ${DIFF_LINES}"
  echo "Diff source: ${DIFF_SOURCE} (base: ${BASE_REF})"
  if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
    echo "Path filters: ${PATH_FILTERS[*]}"
  fi
  echo "Provider:    ${REQUESTED_PROVIDER}"
  echo "Output dir:  ${OUTPUT_DIR}"
  echo ""
  local found_log=0
  for log in "$OUTPUT_DIR"/review-"$TIMESTAMP".*.stderr.log; do
    [[ -f "$log" ]] || continue
    found_log=1
    echo "Stderr log: $log"
  done
  for partial in "$OUTPUT_DIR"/review-"$TIMESTAMP".*.partial.md "$OUTPUT_DIR"/review-"$TIMESTAMP".*.invalid.md; do
    [[ -f "$partial" ]] || continue
    echo "Artifact:   $partial"
  done
  for prompt in "$OUTPUT_DIR"/review-"$TIMESTAMP".*.prompt.md; do
    [[ -f "$prompt" ]] || continue
    echo "Prompt:     $prompt"
  done
  if [[ "$found_log" -eq 0 ]]; then
    echo "Stderr logs: (none — providers may have been unavailable)"
  fi
}

# Emit periodic progress so calling agents don't time out during long provider runs.
_heartbeat_start() {
  local display_name="$1" start_time="$2"
  (while true; do
    sleep 15
    echo "  [$display_name] Waiting for response ($(($(date +%s) - start_time))s elapsed)..." >&2
  done) &
  _HEARTBEAT_PID=$!
}
_heartbeat_stop() {
  if [[ -n "${_HEARTBEAT_PID:-}" ]]; then
    kill "$_HEARTBEAT_PID" 2>/dev/null
    wait "$_HEARTBEAT_PID" 2>/dev/null || true
    _HEARTBEAT_PID=""
  fi
}

_secondary_review_enabled() {
  [[ -n "$SECONDARY_PROVIDER" && "$SECONDARY_PROVIDER" != "none" && "$SECONDARY_PROVIDER" != "off" && "$SECONDARY_PROVIDER" != "0" ]]
}

_run_secondary_review() {
  local primary_provider="$1"
  local primary_artifact="$2"
  local primary_saved="$OUTPUT_DIR/review-$TIMESTAMP.primary-$primary_provider.md"
  local secondary_artifact="$OUTPUT_DIR/review-$TIMESTAMP.secondary-$SECONDARY_PROVIDER.md"
  local secondary_stderr="$OUTPUT_DIR/review-$TIMESTAMP.secondary-$SECONDARY_PROVIDER.stderr.log"
  local secondary_timeout
  local files_reviewed="(see primary artifact)"
  local primary_model primary_effort secondary_model secondary_effort

  if [[ ${#PATH_FILTERS[@]} -gt 0 ]]; then
    files_reviewed="${PATH_FILTERS[*]}"
  fi

  if ! review_provider_is_available "$SECONDARY_PROVIDER"; then
    echo "Error: Secondary provider '$SECONDARY_PROVIDER' is not available in PATH." >&2
    _emit_failure_summary "Secondary provider unavailable ($SECONDARY_PROVIDER)"
    exit 1
  fi

  mv "$primary_artifact" "$primary_saved"
  secondary_timeout="$(review_provider_timeout "$SECONDARY_PROVIDER" "$DEFAULT_TIMEOUT")"
  echo "Trying secondary provider: $(review_provider_display_name "$SECONDARY_PROVIDER") (timeout ${secondary_timeout}s)" >&2

  rm -f "$secondary_artifact"
  START_TIME=$(date +%s)
  _heartbeat_start "Secondary $(review_provider_display_name "$SECONDARY_PROVIDER")" "$START_TIME"
  : >"$USAGE_FILE"
  if review_provider_run "$SECONDARY_PROVIDER" "$PROMPT_FILE" "$secondary_artifact" "$secondary_stderr" "$secondary_timeout" "$SECONDARY_MODEL" "$SECONDARY_EFFORT" "$USAGE_FILE"; then
    _heartbeat_stop
    ELAPSED=$(($(date +%s) - START_TIME))
    _record_loop_metrics ok "$SECONDARY_PROVIDER" "$secondary_artifact" secondary "$SECONDARY_MODEL" "$SECONDARY_EFFORT"
  else
    local secondary_exit=$?
    _heartbeat_stop
    ELAPSED=$(($(date +%s) - START_TIME))
    _record_loop_metrics failed "$SECONDARY_PROVIDER" "" secondary "$SECONDARY_MODEL" "$SECONDARY_EFFORT"
    echo "Error: Secondary $(review_provider_display_name "$SECONDARY_PROVIDER") invocation failed (exit $secondary_exit)" >&2
    _emit_failure_summary "Secondary provider failed ($SECONDARY_PROVIDER)"
    exit 1
  fi

  if ! review_provider_has_meaningful_content "$secondary_artifact"; then
    echo "Error: Secondary $(review_provider_display_name "$SECONDARY_PROVIDER") completed but review file is empty or whitespace-only." >&2
    rm -f "$secondary_artifact"
    _emit_failure_summary "Secondary provider returned empty output ($SECONDARY_PROVIDER)"
    exit 1
  fi

  if ! python3 "$VALIDATOR" code-review "$secondary_artifact" >/dev/null 2>&1; then
    local normalized_secondary="$OUTPUT_DIR/review-$TIMESTAMP.secondary-$SECONDARY_PROVIDER.normalized.md"
    if python3 "$VALIDATOR" normalize-code-review "$secondary_artifact" >"$normalized_secondary" 2>/dev/null &&
      python3 "$VALIDATOR" code-review "$normalized_secondary" >/dev/null 2>&1; then
      mv "$normalized_secondary" "$secondary_artifact"
      echo "Secondary $(review_provider_display_name "$SECONDARY_PROVIDER") output normalized to the code review contract." >&2
    else
      rm -f "$normalized_secondary"
      echo "Error: Secondary $(review_provider_display_name "$SECONDARY_PROVIDER") output did not match the code review contract." >&2
      python3 "$VALIDATOR" code-review "$secondary_artifact" >&2 || true
      _emit_failure_summary "Secondary contract validation failed ($SECONDARY_PROVIDER)"
      exit 1
    fi
  fi

  _annotate_review_artifact "$secondary_artifact" "$SECONDARY_PROVIDER" "$SECONDARY_MODEL" "$SECONDARY_EFFORT"

  if ! python3 "$SCRIPT_DIR/synthesize-review-artifacts.py" code-review \
    --primary="$primary_saved" \
    --secondary="$secondary_artifact" \
    --primary-provider="$primary_provider" \
    --secondary-provider="$SECONDARY_PROVIDER" \
    --files-reviewed="$files_reviewed" \
    >"$OUTPUT_FILE"; then
    echo "Error: Failed to synthesize dual review artifacts." >&2
    rm -f "$OUTPUT_FILE"
    _emit_failure_summary "Artifact synthesis failed"
    exit 1
  fi

  if ! python3 "$VALIDATOR" code-review "$OUTPUT_FILE" >/dev/null 2>&1; then
    echo "Error: Synthesized review artifact did not match the code review contract." >&2
    python3 "$VALIDATOR" code-review "$OUTPUT_FILE" >&2 || true
    if [[ -f "$OUTPUT_FILE" ]]; then
      local invalid_output="${OUTPUT_FILE%.md}.invalid.md"
      mv "$OUTPUT_FILE" "$invalid_output"
      echo "Invalid synthesized artifact saved to: $invalid_output" >&2
    fi
    _emit_failure_summary "Synthesized artifact validation failed"
    exit 1
  fi

  primary_model="$(review_provider_model "$primary_provider")"
  primary_effort="$(review_provider_effort "$primary_provider")"
  secondary_model="$(review_provider_model "$SECONDARY_PROVIDER" "$SECONDARY_MODEL")"
  secondary_effort="$(review_provider_effort "$SECONDARY_PROVIDER" "$SECONDARY_EFFORT")"
  [[ -n "$primary_model" ]] || primary_model="(provider default)"
  [[ -n "$primary_effort" ]] || primary_effort="(provider default)"
  [[ -n "$secondary_model" ]] || secondary_model="(provider default)"
  [[ -n "$secondary_effort" ]] || secondary_effort="(provider default)"
  python3 "$ANNOTATOR" code-review "$OUTPUT_FILE" \
    --model "primary=$primary_provider/$primary_model, secondary=$SECONDARY_PROVIDER/$secondary_model" \
    --effort "primary=$primary_effort, secondary=$secondary_effort" \
    --base "$BASE_COMMIT" \
    --head "$HEAD_COMMIT" \
    --path-filter "$PATH_FILTER_LABEL" \
    --dispositions "$DISPOSITION_LABEL; synthesized from both accepted artifacts"

  rm -f "$secondary_stderr"
  return 0
}

AVAILABLE_PROVIDER_FOUND=0

for PROVIDER in "${PROVIDERS[@]}"; do
  if ! review_provider_is_available "$PROVIDER"; then
    if [[ "$REQUESTED_PROVIDER" == "auto" ]]; then
      echo "Provider '$PROVIDER' is not available in PATH; trying next fallback." >&2
      continue
    fi

    echo "Error: Requested provider '$PROVIDER' is not available in PATH." >&2
    echo "Install '$PROVIDER' or use --provider auto." >&2
    exit 1
  fi

  AVAILABLE_PROVIDER_FOUND=1
  STDERR_LOG="$OUTPUT_DIR/review-$TIMESTAMP.$PROVIDER.stderr.log"
  PROMPT_PRESERVED="$OUTPUT_DIR/review-$TIMESTAMP.$PROVIDER.prompt.md"
  TIMEOUT_SECONDS="$(review_provider_timeout "$PROVIDER" "$DEFAULT_TIMEOUT")"

  # Preserve the assembled prompt for every attempt; the success branches
  # below rm -f it on a clean validation. On any failure path (timeout,
  # empty output, contract miss, silent provider refusal) the file remains
  # in OUTPUT_DIR so the caller can post-mortem the exact bytes that were
  # sent — invaluable for diagnosing silent-empty failures where stderr
  # offers no signal.
  cp "$PROMPT_FILE" "$PROMPT_PRESERVED" 2>/dev/null || true

  echo "Trying provider: $(review_provider_display_name "$PROVIDER") (timeout ${TIMEOUT_SECONDS}s)" >&2
  if [[ "$PROVIDER" == "claude" ]]; then
    echo "Claude budget: \$${CLAUDE_MAX_BUDGET:-2.00}" >&2
    if [[ -n "${CLAUDE_MODEL:-}" ]]; then
      echo "Claude model override: ${CLAUDE_MODEL}" >&2
    fi
    if [[ -n "${CLAUDE_EFFORT:-}" ]]; then
      echo "Claude effort override: ${CLAUDE_EFFORT}" >&2
    fi
  elif [[ "$PROVIDER" == "gemini" && -n "${GEMINI_MODEL:-}" ]]; then
    echo "Gemini model override: ${GEMINI_MODEL}" >&2
  elif [[ "$PROVIDER" == "codex" ]]; then
    echo "Codex model: $(review_provider_model codex)" >&2
    if [[ -n "${CODEX_EFFORT:-}" ]]; then
      echo "Codex effort override: ${CODEX_EFFORT}" >&2
    fi
  fi

  rm -f "$OUTPUT_FILE"
  START_TIME=$(date +%s)
  _heartbeat_start "$(review_provider_display_name "$PROVIDER")" "$START_TIME"

  : >"$USAGE_FILE"
  if review_provider_run "$PROVIDER" "$PROMPT_FILE" "$OUTPUT_FILE" "$STDERR_LOG" "$TIMEOUT_SECONDS" "" "" "$USAGE_FILE"; then
    _heartbeat_stop
    ELAPSED=$(($(date +%s) - START_TIME))
    echo "$(review_provider_display_name "$PROVIDER") finished in ${ELAPSED}s" >&2

    if review_provider_has_meaningful_content "$OUTPUT_FILE"; then
      if python3 "$VALIDATOR" code-review "$OUTPUT_FILE" >/dev/null 2>&1; then
        _record_loop_metrics ok "$PROVIDER" "$OUTPUT_FILE"
        _annotate_review_artifact "$OUTPUT_FILE" "$PROVIDER"
        rm -f "$STDERR_LOG" "$PROMPT_PRESERVED"
        if _secondary_review_enabled; then
          _run_secondary_review "$PROVIDER" "$OUTPUT_FILE"
        fi
        python3 -m claude_ctx_py.review_parser "$OUTPUT_FILE" 2>/dev/null || true
        echo "$OUTPUT_FILE"
        exit 0
      fi

      NORMALIZED_OUTPUT="$(create_temp_markdown "${OUTPUT_DIR}/review-${TIMESTAMP}.${PROVIDER}.normalized")"
      NORMALIZATION_FAILED=0
      if ! python3 "$VALIDATOR" normalize-code-review "$OUTPUT_FILE" >"$NORMALIZED_OUTPUT" 2>>"$STDERR_LOG"; then
        NORMALIZATION_FAILED=1
      elif python3 "$VALIDATOR" code-review "$NORMALIZED_OUTPUT" >/dev/null 2>&1; then
        if ! cmp -s "$OUTPUT_FILE" "$NORMALIZED_OUTPUT"; then
          RAW_OUTPUT="$OUTPUT_DIR/review-$TIMESTAMP.$PROVIDER.raw.md"
          mv "$OUTPUT_FILE" "$RAW_OUTPUT"
          mv "$NORMALIZED_OUTPUT" "$OUTPUT_FILE"
          echo "Normalized $(review_provider_display_name "$PROVIDER") output to the review contract." >&2
          echo "Raw provider output saved to: $RAW_OUTPUT" >&2
        else
          rm -f "$NORMALIZED_OUTPUT"
        fi
        _record_loop_metrics ok "$PROVIDER" "$OUTPUT_FILE"
        _annotate_review_artifact "$OUTPUT_FILE" "$PROVIDER"
        rm -f "$STDERR_LOG" "$PROMPT_PRESERVED"
        if _secondary_review_enabled; then
          _run_secondary_review "$PROVIDER" "$OUTPUT_FILE"
        fi
        python3 -m claude_ctx_py.review_parser "$OUTPUT_FILE" 2>/dev/null || true
        echo "$OUTPUT_FILE"
        exit 0
      fi
      rm -f "$NORMALIZED_OUTPUT"
      if [[ "$NORMALIZATION_FAILED" -eq 1 ]]; then
        echo "Warning: $(review_provider_display_name "$PROVIDER") output could not be normalized; preserving raw artifact as invalid." >&2
      fi

      _record_loop_metrics invalid "$PROVIDER"
      echo "Error: $(review_provider_display_name "$PROVIDER") output did not match the code review contract." >&2
      python3 "$VALIDATOR" code-review "$OUTPUT_FILE" >&2 || true
      PARTIAL_OUTPUT="$OUTPUT_DIR/review-$TIMESTAMP.$PROVIDER.invalid.md"
      mv "$OUTPUT_FILE" "$PARTIAL_OUTPUT"
      echo "Invalid output saved to: $PARTIAL_OUTPUT" >&2
      if [[ "$REQUESTED_PROVIDER" == "auto" ]]; then
        echo "Trying next provider fallback..." >&2
        continue
      fi
      _emit_failure_summary "Contract validation failed ($PROVIDER)"
      exit 1
    fi

    _record_loop_metrics empty "$PROVIDER"
    echo "Error: $(review_provider_display_name "$PROVIDER") completed (exit 0) but review file is empty or whitespace-only." >&2
    echo "  Prompt size: ${PROMPT_SIZE} bytes" >&2
    echo "  Diff lines: ${DIFF_LINES}" >&2
    echo "  Prompt head:" >&2
    head -3 "$PROMPT_FILE" | sed 's/^/    /' >&2
    echo "  Prompt tail:" >&2
    tail -3 "$PROMPT_FILE" | sed 's/^/    /' >&2
  else
    EXIT_CODE=$?
    _heartbeat_stop
    ELAPSED=$(($(date +%s) - START_TIME))

    if [[ "$EXIT_CODE" -eq 124 ]]; then
      _record_loop_metrics timeout "$PROVIDER"
      echo "Error: $(review_provider_display_name "$PROVIDER") timed out after ${ELAPSED}s (limit: ${TIMEOUT_SECONDS}s)" >&2
    else
      _record_loop_metrics failed "$PROVIDER"
      echo "Error: $(review_provider_display_name "$PROVIDER") invocation failed (exit $EXIT_CODE) after ${ELAPSED}s" >&2
    fi
  fi

  if [[ -s "$STDERR_LOG" ]]; then
    echo "  $(review_provider_display_name "$PROVIDER") stderr:" >&2
    sed 's/^/    /' "$STDERR_LOG" >&2
  fi

  if review_provider_has_meaningful_content "$OUTPUT_FILE"; then
    PARTIAL_OUTPUT="$OUTPUT_DIR/review-$TIMESTAMP.$PROVIDER.partial.md"
    mv "$OUTPUT_FILE" "$PARTIAL_OUTPUT"
    echo "Partial output saved to: $PARTIAL_OUTPUT" >&2
  elif [[ -e "$OUTPUT_FILE" ]]; then
    rm -f "$OUTPUT_FILE"
  fi

  if [[ "$REQUESTED_PROVIDER" == "auto" ]]; then
    echo "Trying next provider fallback..." >&2
    continue
  fi

  _emit_failure_summary "Provider $PROVIDER failed (exit ${EXIT_CODE:-1})"
  exit 1
done

if [[ "$AVAILABLE_PROVIDER_FOUND" -eq 0 ]]; then
  echo "Error: No review providers are available in PATH. Install 'claude', 'gemini', or 'codex', or use the fresh-context Codex fallback." >&2
  _emit_failure_summary "No providers available"
else
  echo "Error: All review providers failed. Inspect stderr logs above or use the fresh-context Codex fallback." >&2
  _emit_failure_summary "All providers failed"
fi
exit 1
