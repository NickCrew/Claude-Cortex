#!/usr/bin/env python3
"""Find which test is responsible for filesystem/state pollution.

Two modes:

  scan (default)
    Isolated scan. Runs each matching test file one at a time and checks
    for the pollution path after every run. This is a linear scan, not a
    bisection — it reports the exact test whose run first produced the
    pollution marker.

  bisect-prefix
    For pollution that only appears when tests run together in a specific
    order (not from any single test in isolation). Runs one ordered prefix
    of the matched test files per invocation and reports whether that
    prefix reproduces the pollution, so you can narrow the prefix length
    across repeated invocations. Requires a clean starting state on every
    invocation — this tool never deletes or resets state for you.

Exit codes:
  0  clean — no pollution found, no test-command failures
  1  polluter found — pollution appeared during the run
  2  zero test files matched the given pattern(s)
  3  pollution already existed before the scan started
  4  no pollution found, but one or more test commands exited non-zero

Usage:
  find_polluter.py --check-path .git --test-dir . \\
      --pattern 'src/**/*.test.ts' --test-command 'npm test -- {test}'

  find_polluter.py --check-path .git --test-dir . \\
      --pattern 'src/**/*.test.ts' --test-command 'npm test -- {test}' \\
      --mode bisect-prefix --prefix-length 8
"""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence


@dataclass
class CommandFailure:
    test: str
    command: str
    returncode: int


@dataclass
class ScanResult:
    exit_code: int
    message: str
    polluter: Optional[str] = None
    command_failures: List[CommandFailure] = field(default_factory=list)


def _resolve_check_path(test_dir: Path, check_path: str) -> Path:
    candidate = Path(check_path)
    return candidate if candidate.is_absolute() else test_dir / candidate


def _collect_test_files(test_dir: Path, patterns: Sequence[str]) -> List[Path]:
    matches: set[Path] = set()
    for pattern in patterns:
        matches.update(test_dir.glob(pattern))
    return sorted((p for p in matches if p.is_file()), key=lambda p: p.as_posix())


def _build_command(template: str, test_dir: Path, test_file: Path) -> str:
    rel = test_file.relative_to(test_dir).as_posix()
    return template.replace("{test}", shlex.quote(rel))


def _run_command(command: str, cwd: Path) -> int:
    result = subprocess.run(
        command,
        shell=True,
        cwd=cwd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return result.returncode


def scan(
    test_dir: Path,
    check_path: Path,
    patterns: Sequence[str],
    test_command: str,
) -> ScanResult:
    test_files = _collect_test_files(test_dir, patterns)
    if not test_files:
        return ScanResult(
            exit_code=2,
            message=(
                f"No test files matched pattern(s) {list(patterns)!r} under {test_dir}. "
                "Refusing to report success for zero matches."
            ),
        )

    if check_path.exists():
        return ScanResult(
            exit_code=3,
            message=(
                f"Pollution already exists at {check_path} before the scan started. "
                "Clean it up manually (this tool will not delete state for you) and rerun."
            ),
        )

    command_failures: List[CommandFailure] = []
    for test_file in test_files:
        command = _build_command(test_command, test_dir, test_file)
        rel = test_file.relative_to(test_dir).as_posix()
        returncode = _run_command(command, cwd=test_dir)

        if check_path.exists():
            failure_note = (
                f" (test command also exited {returncode})" if returncode != 0 else ""
            )
            return ScanResult(
                exit_code=1,
                message=(
                    f"Polluter found.\n"
                    f"  test: {rel}\n"
                    f"  command: {command}\n"
                    f"  created: {check_path}{failure_note}"
                ),
                polluter=rel,
                command_failures=command_failures,
            )

        if returncode != 0:
            command_failures.append(CommandFailure(rel, command, returncode))

    if command_failures:
        lines = [
            f"  {f.test}: `{f.command}` exited {f.returncode}" for f in command_failures
        ]
        return ScanResult(
            exit_code=4,
            message=(
                "No pollution found, but "
                f"{len(command_failures)} test command(s) failed to run:\n"
                + "\n".join(lines)
            ),
            command_failures=command_failures,
        )

    return ScanResult(
        exit_code=0,
        message=f"No polluter found. {len(test_files)} test file(s) ran clean.",
    )


def bisect_prefix(
    test_dir: Path,
    check_path: Path,
    patterns: Sequence[str],
    test_command: str,
    prefix_length: int,
) -> ScanResult:
    test_files = _collect_test_files(test_dir, patterns)
    if not test_files:
        return ScanResult(
            exit_code=2,
            message=(
                f"No test files matched pattern(s) {list(patterns)!r} under {test_dir}. "
                "Refusing to report success for zero matches."
            ),
        )

    if prefix_length < 1 or prefix_length > len(test_files):
        return ScanResult(
            exit_code=2,
            message=(
                f"--prefix-length must be between 1 and {len(test_files)} "
                f"(matched {len(test_files)} test file(s)), got {prefix_length}."
            ),
        )

    if check_path.exists():
        return ScanResult(
            exit_code=3,
            message=(
                f"Pollution already exists at {check_path} before this round. "
                "Clean it up manually and rerun this prefix length."
            ),
        )

    prefix = test_files[:prefix_length]
    command_failures: List[CommandFailure] = []
    for test_file in prefix:
        command = _build_command(test_command, test_dir, test_file)
        rel = test_file.relative_to(test_dir).as_posix()
        returncode = _run_command(command, cwd=test_dir)
        if returncode != 0:
            command_failures.append(CommandFailure(rel, command, returncode))

    names = [t.relative_to(test_dir).as_posix() for t in prefix]

    if check_path.exists():
        return ScanResult(
            exit_code=1,
            message=(
                f"Prefix of length {prefix_length} reproduces the pollution.\n"
                f"  candidates (in order run): {names}\n"
                "  Narrow further with a smaller --prefix-length, or if length 1, "
                f"this test alone is the polluter: {names[0]}\n"
                "  Clean up the pollution manually before the next round."
            ),
            command_failures=command_failures,
        )

    return ScanResult(
        exit_code=0,
        message=(
            f"Prefix of length {prefix_length} is clean.\n"
            f"  tried: {names}\n"
            "  Try a larger --prefix-length to include more of the ordered set."
        ),
        command_failures=command_failures,
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--test-dir",
        required=True,
        help="Explicit working directory that test patterns and the check path are relative to.",
    )
    parser.add_argument(
        "--check-path",
        required=True,
        help="File or directory whose existence indicates pollution. "
        "Relative paths are resolved against --test-dir.",
    )
    parser.add_argument(
        "--pattern",
        dest="patterns",
        action="append",
        required=True,
        help="Glob pattern for test files, relative to --test-dir. Repeatable.",
    )
    parser.add_argument(
        "--test-command",
        required=True,
        help="Command template with a literal '{test}' placeholder, e.g. "
        "'npm test -- {test}' or 'pytest {test}'. The placeholder is replaced "
        "with the shell-quoted, slash-separated relative test path.",
    )
    parser.add_argument(
        "--mode",
        choices=("scan", "bisect-prefix"),
        default="scan",
        help="'scan' runs each test file in isolation (default). "
        "'bisect-prefix' runs an ordered prefix for order-dependent pollution.",
    )
    parser.add_argument(
        "--prefix-length",
        type=int,
        default=None,
        help="Required for --mode bisect-prefix: how many tests (in matched order) to run this round.",
    )
    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    test_dir = Path(args.test_dir)
    if not test_dir.is_dir():
        print(f"error: --test-dir {args.test_dir!r} is not a directory", file=sys.stderr)
        return 2
    test_dir = test_dir.resolve()
    check_path = _resolve_check_path(test_dir, args.check_path)

    if args.mode == "scan":
        result = scan(test_dir, check_path, args.patterns, args.test_command)
    else:
        if args.prefix_length is None:
            print("error: --mode bisect-prefix requires --prefix-length", file=sys.stderr)
            return 2
        result = bisect_prefix(
            test_dir, check_path, args.patterns, args.test_command, args.prefix_length
        )

    stream = sys.stdout if result.exit_code in (0, 1) else sys.stderr
    print(result.message, file=stream)
    return result.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
