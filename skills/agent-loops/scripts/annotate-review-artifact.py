#!/usr/bin/env python3
"""Add execution metadata to an accepted review or audit artifact."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


FIELDS = (
    "Model",
    "Effort",
    "Base commit",
    "Head commit",
    "Path filter",
    "Finding dispositions",
)


def metadata_lines(args: argparse.Namespace) -> list[str]:
    values = {
        "Model": args.model,
        "Effort": args.effort,
        "Base commit": args.base,
        "Head commit": args.head,
        "Path filter": args.path_filter,
        "Finding dispositions": args.dispositions,
    }
    return [f"**{field}:** {values[field]}" for field in FIELDS]


def annotate(text: str, mode: str, lines: list[str]) -> str:
    cleaned = text
    for field in FIELDS:
        cleaned = re.sub(
            rf"^\*\*{re.escape(field)}:\*\*.*\n?",
            "",
            cleaned,
            flags=re.MULTILINE,
        )

    anchor = (
        r"^(\*\*Iteration:\*\*.*)$" if mode == "code-review" else r"^(\*\*Mode:\*\*.*)$"
    )
    match = re.search(anchor, cleaned, flags=re.MULTILINE)
    if not match:
        raise SystemExit(f"Cannot annotate {mode}: metadata anchor is missing")

    block = "\n".join(lines)
    return f"{cleaned[:match.end()]}\n{block}{cleaned[match.end():]}"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("code-review", "test-audit"))
    parser.add_argument("artifact", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--effort", required=True)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", required=True)
    parser.add_argument("--path-filter", required=True)
    parser.add_argument("--dispositions", required=True)
    args = parser.parse_args()

    text = args.artifact.read_text(encoding="utf-8")
    args.artifact.write_text(
        annotate(text, args.mode, metadata_lines(args)), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
