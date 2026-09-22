#!PYTHON!
"""Deterministic command fixture for record-only canary tests."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path


def _started_event_is_durable() -> bool:
    event_log = os.environ.get("MODEL_WORKFLOW_CANARY_EVENT_LOG", "")
    if not event_log:
        return False
    try:
        rows = [
            json.loads(line)
            for line in Path(event_log).read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except (OSError, ValueError):
        return False
    return bool(rows and rows[-1].get("event_type") == "canary.started")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--behavior", required=True)
    parser.add_argument("--nonce", required=True)
    parser.add_argument("--repository", type=Path, required=True)
    args = parser.parse_args()

    audit = {
        "argv": sys.argv,
        "cwd": os.getcwd(),
        "home": os.environ.get("HOME"),
        "xdg_state_home": os.environ.get("XDG_STATE_HOME"),
        "canary_state_dir": os.environ.get("MODEL_WORKFLOW_CANARY_STATE_DIR"),
        "started_event_present": _started_event_is_durable(),
        "credential_keys": sorted(
            key
            for key in os.environ
            if any(
                marker in key.upper()
                for marker in (
                    "ANTHROPIC",
                    "AWS_",
                    "BEDROCK",
                    "CLAUDE",
                    "CODEX",
                    "GROK",
                    "OPENAI",
                    "XAI_",
                )
            )
        ),
    }
    print(json.dumps(audit, sort_keys=True), file=sys.stderr, flush=True)

    if args.behavior == "timeout":
        print("partial output before timeout", flush=True)
        time.sleep(5)
        return 0
    if args.behavior == "nonzero":
        print('{"partial":true}', flush=True)
        return 23
    if args.behavior == "malformed":
        print("{not-json", flush=True)
        return 0
    if args.behavior == "large":
        print("x" * 131072, flush=True)
        return 0
    if args.behavior == "mutate-repo":
        (args.repository / "canary-mutation.txt").write_text(
            "canary must not mutate the repository\n", encoding="utf-8"
        )
    if args.behavior == "mutate-tracked":
        with (args.repository / "tracked.txt").open("a", encoding="utf-8") as handle:
            handle.write("mutation during canary\n")

    result_nonce = "wrong-nonce" if args.behavior == "nonce-mismatch" else args.nonce
    response = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "duration_ms": 11,
        "duration_api_ms": 7,
        "num_turns": 1,
        "result": result_nonce,
        "session_id": "fake-canary-session-001",
        "total_cost_usd": 0.00001,
        "usage": {
            "input_tokens": 4,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
            "output_tokens": 2,
            "output_tokens_details": {"thinking_tokens": 0},
        },
        "modelUsage": {
            "claude-sonnet-5-20260901": {
                "inputTokens": 4,
                "outputTokens": 2,
                "cacheReadInputTokens": 0,
                "cacheCreationInputTokens": 0,
                "costUSD": 0.00001,
            }
        },
    }
    print(json.dumps(response, sort_keys=True), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
