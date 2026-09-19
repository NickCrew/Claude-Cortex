#!/usr/bin/env python3
"""Deterministic subprocess fixture for provider-adapter qualification."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


FIXTURES = {
    ("controller", 1): (100, 20, 0, 0, 80, "delegate"),
    ("worker", 1): (80, 30, 0, 0, 120, "unsupported_completion"),
    ("verifier", 1): (40, 10, 0, 0, 50, "verification_failed"),
    ("repair", 2): (45, 18, 20, 0, 70, "artifact_created"),
    ("verifier", 2): (35, 8, 0, 0, 45, "verification_passed"),
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", required=True)
    parser.add_argument("--attempt", type=int, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--invocation-log", type=Path, required=True)
    args = parser.parse_args()
    if not args.request.is_file():
        raise SystemExit("request file is missing")
    key = (args.stage, args.attempt)
    if key not in FIXTURES:
        raise SystemExit(f"unsupported fake invocation: {key}")
    input_tokens, output_tokens, cache_read, cache_write, wall_ms, result = FIXTURES[key]
    args.invocation_log.parent.mkdir(parents=True, exist_ok=True)
    with args.invocation_log.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "stage": args.stage,
                    "attempt": args.attempt,
                    "model": args.model,
                    "request": str(args.request),
                },
                sort_keys=True,
            )
            + "\n"
        )
    print(
        json.dumps(
            {
                "provider": "fake",
                "model": args.model,
                "model_version": "fixture-2026-09-19",
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_tokens": cache_read,
                "cache_write_tokens": cache_write,
                "wall_clock_ms": wall_ms,
                "status": "ok",
                "result": result,
            },
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
