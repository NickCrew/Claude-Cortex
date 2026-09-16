#!/usr/bin/env bash
#
# review-provider.sh — Shared provider helpers for agent-loops review scripts.
#
# Source this file from specialist-review.sh and diff-test-audit.sh.
#
# Providers: claude and codex are supported. gemini is DEPRECATED: it is
# never selected by `auto` and warns when requested explicitly.

review_provider_detect_self() {
  local self_provider="${AGENT_LOOPS_SELF_PROVIDER:-}"

  case "$self_provider" in
    claude | gemini | codex)
      echo "$self_provider"
      return 0
      ;;
    "")
      ;;
    *)
      echo "Warning: Unsupported AGENT_LOOPS_SELF_PROVIDER '$self_provider'; ignoring it." >&2
      ;;
  esac

  if [[ -n "${CODEX_THREAD_ID:-}" || -n "${CODEX_MANAGED_BY_NPM:-}" ]]; then
    echo "codex"
    return 0
  fi

  if [[ -n "${GEMINI_CLI_NO_RELAUNCH:-}" || -n "${GEMINI_CLI_ACTIVITY_LOG_TARGET:-}" ]]; then
    echo "gemini"
    return 0
  fi

  if [[ -n "${CLAUDECODE:-}" ]]; then
    echo "claude"
    return 0
  fi

  echo ""
}

# Gemini is deprecated in agent-loops: it is never chosen by `auto`, and an
# explicit --provider gemini still runs but warns. Remove the provider branch
# entirely once nothing depends on it.
review_provider_is_deprecated() {
  [[ "$1" == "gemini" ]]
}

review_provider_warn_deprecated() {
  local provider="$1"

  if review_provider_is_deprecated "$provider"; then
    echo "Warning: provider '$provider' is deprecated in agent-loops and will be removed. Use claude or codex." >&2
  fi
}

review_provider_candidates() {
  local requested="${1:-auto}"
  local self_provider="${2:-}"
  local -a default_order=(claude codex)
  local provider

  case "$requested" in
    auto)
      for provider in "${default_order[@]}"; do
        if [[ "$provider" != "$self_provider" ]]; then
          printf '%s\n' "$provider"
        fi
      done
      # A deprecated self-provider is not resurrected as the last resort.
      if [[ -n "$self_provider" ]] && ! review_provider_is_deprecated "$self_provider"; then
        printf '%s\n' "$self_provider"
      fi
      ;;
    gemini)
      review_provider_warn_deprecated "$requested"
      printf '%s\n' "$requested"
      ;;
    claude | codex)
      printf '%s\n' "$requested"
      ;;
    *)
      echo "Error: Unsupported provider '$requested'. Use auto, claude, or codex (gemini is deprecated)." >&2
      return 1
      ;;
  esac
}

review_provider_is_available() {
  local provider="$1"
  command -v "$provider" >/dev/null 2>&1
}

review_provider_display_name() {
  case "$1" in
    claude)
      echo "Claude"
      ;;
    gemini)
      echo "Gemini"
      ;;
    codex)
      echo "Codex"
      ;;
    *)
      echo "$1"
      ;;
  esac
}

review_provider_timeout() {
  local provider="$1"
  local fallback="$2"

  case "$provider" in
    claude)
      echo "${CLAUDE_TIMEOUT:-$fallback}"
      ;;
    gemini)
      echo "${GEMINI_TIMEOUT:-$fallback}"
      ;;
    codex)
      echo "${CODEX_TIMEOUT:-$fallback}"
      ;;
    *)
      echo "$fallback"
      ;;
  esac
}

review_provider_has_meaningful_content() {
  local file="$1"

  [[ -s "$file" ]] && LC_ALL=C grep -q '[^[:space:]]' "$file"
}

review_provider_model() {
  local provider="$1"
  local override="${2:-}"

  if [[ -n "$override" ]]; then
    echo "$override"
    return 0
  fi

  case "$provider" in
    claude)
      echo "${CLAUDE_MODEL:-sonnet}"
      ;;
    gemini)
      echo "${GEMINI_MODEL:-}"
      ;;
    codex)
      echo "${CODEX_MODEL:-gpt-5.6-sol}"
      ;;
    *)
      echo ""
      ;;
  esac
}

review_provider_effort() {
  local provider="$1"
  local override="${2:-}"

  if [[ -n "$override" ]]; then
    echo "$override"
    return 0
  fi

  case "$provider" in
    claude)
      echo "${CLAUDE_EFFORT:-}"
      ;;
    codex)
      echo "${CODEX_EFFORT:-}"
      ;;
    *)
      echo ""
      ;;
  esac
}

review_provider_secondary_effort() {
  local script_override="${1:-}"
  echo "${script_override:-${AGENT_LOOPS_SECONDARY_EFFORT:-}}"
}

review_provider_claude_auth() {
  # Check if Claude CLI can authenticate in this process context.
  # Returns 0 if auth is available, 1 if not.
  # On failure, prints diagnostic guidance to stderr.

  # Fast path: API key is always portable across process contexts.
  if [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
    return 0
  fi

  # Fast path: setup-token OAuth is file-based, works from sandboxed apps.
  if [[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]]; then
    return 0
  fi

  # Probe keychain-based OAuth — this fails from sandboxed apps (e.g. Codex)
  # whose subprocesses can't read the "Claude Code-credentials" keychain item.
  local status_json
  status_json="$(claude auth status 2>/dev/null)" || true

  if printf '%s' "$status_json" | grep -q '"loggedIn": *true'; then
    return 0
  fi

  echo "Error: Claude CLI is not authenticated in this process context." >&2
  echo "" >&2
  echo "  Claude stores OAuth tokens in the macOS keychain. Subprocesses spawned" >&2
  echo "  by sandboxed apps (Codex, etc.) often cannot read that keychain item." >&2
  echo "" >&2
  echo "  Fix (pick one):" >&2
  echo "    1. Run 'claude setup-token' in a terminal, then add to your shell profile:" >&2
  echo "       export CLAUDE_CODE_OAUTH_TOKEN=<token>" >&2
  echo "    2. Export an API key:  export ANTHROPIC_API_KEY=sk-ant-..." >&2
  echo "    3. Use a different provider:  --provider gemini  or  --provider codex" >&2
  echo "" >&2
  return 1
}

review_provider_run() {
  local provider="$1"
  local prompt_file="$2"
  local output_file="$3"
  local stderr_log="$4"
  local timeout_seconds="$5"
  local model_override="${6:-}"
  local effort_override="${7:-}"
  # Optional: raw provider stdout carrying token usage, for loop-metrics.
  local usage_file="${8:-}"

  case "$provider" in
    claude)
      local max_budget="${CLAUDE_MAX_BUDGET:-2.00}"
      local model
      local effort
      model="$(review_provider_model claude "$model_override")"
      effort="$(review_provider_effort claude "$effort_override")"

      unset CLAUDECODE 2>/dev/null || true

      if ! review_provider_claude_auth; then
        return 1
      fi

      local -a claude_cmd=(claude --print
        --no-session-persistence
        --max-budget-usd "$max_budget"
        --strict-mcp-config
        --disable-slash-commands
      )

      # Cold-start trim. Both prompt templates tell the reviewer to use no
      # tools and inline everything it needs, so the built-in tool schemas and
      # the CLAUDE.md/rules/hooks/plugin payload were shipped and discarded on
      # every invocation. AGENT_LOOPS_CLAUDE_SAFE_MODE and
      # AGENT_LOOPS_CLAUDE_TOOLS opt back out; the SKILL.md provider-selection
      # section carries the dated measurement behind this.

      # --bare skips hooks, plugins, LSP, CLAUDE.md, and keychain reads
      # that commonly fail in sandboxed subprocesses.
      # IMPORTANT: --bare only supports ANTHROPIC_API_KEY, not OAuth tokens.
      # Do NOT use --bare with CLAUDE_CODE_OAUTH_TOKEN; it will be ignored.
      # --safe-mode is the OAuth-compatible stand-in: it disables CLAUDE.md,
      # skills, plugins, hooks, and MCP while auth, model selection, and the
      # built-in tools keep working normally.
      if [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
        claude_cmd+=(--bare)
      elif [[ "${AGENT_LOOPS_CLAUDE_SAFE_MODE:-1}" != "0" ]]; then
        claude_cmd+=(--safe-mode)
      fi

      # The reviewer needs no tools: the prompt already carries the perspective
      # catalog, the complete current files, and the diff, and both templates
      # say "No tools." An empty value disables all built-in tools; set
      # AGENT_LOOPS_CLAUDE_TOOLS to a comma-separated list (e.g. "Read,Grep")
      # if a prompt ever does need lookup.
      claude_cmd+=(--tools "${AGENT_LOOPS_CLAUDE_TOOLS-}")

      claude_cmd+=(--model "$model")
      if [[ -n "$effort" ]]; then
        claude_cmd+=(--effort "$effort")
      fi

      # --output-format json wraps the review in an envelope that also carries
      # usage and total_cost_usd. The review is unwrapped back out below, so the
      # artifact on disk is unchanged.
      if [[ -n "$usage_file" ]]; then
        claude_cmd+=(--output-format json)
      fi

      echo "Claude command: ${claude_cmd[*]}" >&2
      echo "Prompt size: $(wc -c <"$prompt_file" | tr -d ' ') bytes" >&2

      # Tee stderr to terminal for real-time progress visibility while
      # still capturing it in the log for post-mortem diagnostics.
      timeout "$timeout_seconds" "${claude_cmd[@]}" \
        <"$prompt_file" >"$output_file" 2> >(tee "$stderr_log" >&2)
      local claude_exit=$?

      # Split the envelope: usage to the metrics sidecar, review text back into
      # the artifact. A payload that is not the JSON envelope (an older stub, or
      # a run without usage capture) passes through untouched.
      if [[ -n "$usage_file" && -s "$output_file" ]]; then
        if python3 - "$output_file" "$usage_file" <<'PYEOF'; then
import json, sys, shutil

artifact, usage = sys.argv[1], sys.argv[2]
raw = open(artifact, encoding="utf-8", errors="replace").read()
try:
    payload = json.loads(raw)
except ValueError:
    sys.exit(1)
if not isinstance(payload, dict) or "result" not in payload:
    sys.exit(1)
shutil.copyfile(artifact, usage)
open(artifact, "w", encoding="utf-8").write(payload["result"])
PYEOF
          :
        else
          echo "Note: Claude output was not a JSON envelope; usage not captured." >&2
          : >"$usage_file"
        fi
      fi

      # Detect auth failures that slip past the pre-flight check.
      # Claude sometimes exits 0 but writes "Not logged in" to output
      # instead of a review — catch it early so the fallback chain
      # picks up immediately without leaving a partial artifact.
      if [[ -s "$output_file" ]] && head -5 "$output_file" | grep -qi "not logged in\|please run /login\|sign in required"; then
        echo "Error: Claude output indicates auth failure (not logged in)." >&2
        rm -f "$output_file"
        return 1
      fi

      return "$claude_exit"
      ;;
    gemini)
      review_provider_warn_deprecated gemini

      local -a cmd
      cmd=(gemini --prompt "" --output-format text --approval-mode plan
        --allowed-mcp-server-names _none_
      )

      local model
      model="$(review_provider_model gemini "$model_override")"
      if [[ -n "$model" ]]; then
        cmd+=(--model "$model")
      fi

      echo "Gemini command: ${cmd[*]}" >&2

      timeout "$timeout_seconds" "${cmd[@]}" \
        <"$prompt_file" >"$output_file" 2>"$stderr_log"
      ;;
    codex)
      local -a cmd
      local model
      local effort
      cmd=(codex exec --ephemeral --skip-git-repo-check -C "$(pwd -P)")

      model="$(review_provider_model codex "$model_override")"
      effort="$(review_provider_effort codex "$effort_override")"
      if [[ -n "$model" ]]; then
        cmd+=(-m "$model")
      fi
      if [[ -n "$effort" ]]; then
        cmd+=(-c "model_reasoning_effort=\"$effort\"")
      fi
      if [[ -n "$usage_file" ]]; then
        # Codex already writes the artifact via -o, so stdout is free to carry
        # the JSONL event stream whose turn.completed event holds usage.
        cmd+=(--json)
      fi
      cmd+=(-s read-only -o "$output_file" -)

      # Clear parent session env vars so the nested codex exec doesn't
      # try to join or conflict with the calling Codex session.
      unset CODEX_THREAD_ID 2>/dev/null || true
      unset CODEX_MANAGED_BY_NPM 2>/dev/null || true

      echo "Codex command: ${cmd[*]}" >&2

      if [[ -n "$usage_file" ]]; then
        timeout "$timeout_seconds" "${cmd[@]}" \
          <"$prompt_file" >"$usage_file" 2>"$stderr_log"
      else
        timeout "$timeout_seconds" "${cmd[@]}" \
          <"$prompt_file" >/dev/null 2>"$stderr_log"
      fi
      ;;
    *)
      echo "Error: Unsupported provider '$provider'." >&2
      return 1
      ;;
  esac
}
