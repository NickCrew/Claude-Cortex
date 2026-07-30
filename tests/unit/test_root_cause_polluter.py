"""Subprocess-based tests for skills/root-cause-tracing/scripts/find_polluter.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "skills/root-cause-tracing/scripts/find_polluter.py"


def _run(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )


def _write_test_file(
    test_dir: Path, rel_path: str, *, pollutes: bool, exits_nonzero: bool = False
) -> Path:
    """Write a fake "test file" plus a matching runnable script.

    The runnable script (same stem, .run.sh) is what --test-command invokes;
    it optionally creates the pollution marker and/or exits non-zero.
    """
    test_file = test_dir / rel_path
    test_file.parent.mkdir(parents=True, exist_ok=True)
    test_file.write_text("// fake test file\n", encoding="utf-8")

    runner = test_file.with_suffix(test_file.suffix + ".run.sh")
    lines = ["#!/bin/sh"]
    if pollutes:
        lines.append(f"touch '{ (test_dir / '.pollution-marker').as_posix() }'")
    if exits_nonzero:
        lines.append("exit 7")
    else:
        lines.append("exit 0")
    runner.write_text("\n".join(lines) + "\n", encoding="utf-8")
    runner.chmod(0o755)
    return test_file


def _command_for(rel_path: str) -> str:
    # {test} is replaced with the shell-quoted relative test path by the script.
    return "sh " + rel_path + ".run.sh"


class TestZeroMatches:
    def test_zero_matches_exits_2(self, tmp_path: Path) -> None:
        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "nomatch/**/*.test.js",
                "--test-command", "true",
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 2
        assert "No test files matched" in result.stderr


class TestBaselinePollution:
    def test_pre_existing_pollution_exits_3(self, tmp_path: Path) -> None:
        _write_test_file(tmp_path, "a.test.js", pollutes=False)
        (tmp_path / ".pollution-marker").write_text("already here\n")

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 3
        assert "already exists" in result.stderr


class TestCleanSet:
    def test_clean_set_exits_0(self, tmp_path: Path) -> None:
        _write_test_file(tmp_path, "a.test.js", pollutes=False)
        _write_test_file(tmp_path, "b.test.js", pollutes=False)

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 0
        assert "No polluter found" in result.stdout
        assert "2 test file" in result.stdout


class TestSinglePolluter:
    def test_identifies_the_polluting_test(self, tmp_path: Path) -> None:
        _write_test_file(tmp_path, "a.test.js", pollutes=False)
        _write_test_file(tmp_path, "b.test.js", pollutes=True)
        _write_test_file(tmp_path, "c.test.js", pollutes=False)

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 1
        assert "b.test.js" in result.stdout
        # c.test.js never ran because the scan stops at the first polluter.
        assert "c.test.js" not in result.stdout


class TestCommandFailure:
    def test_test_command_failure_is_distinguished_from_pollution(
        self, tmp_path: Path
    ) -> None:
        _write_test_file(tmp_path, "a.test.js", pollutes=False, exits_nonzero=True)

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 4
        assert "test command(s) failed" in result.stderr
        assert "exited 7" in result.stderr


class TestFilenamesWithSpaces:
    def test_filename_with_space_is_handled(self, tmp_path: Path) -> None:
        _write_test_file(tmp_path, "has space.test.js", pollutes=True)

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 1
        assert "has space.test.js" in result.stdout


class TestPrefixBisectionMode:
    def test_prefix_reproduces_pollution(self, tmp_path: Path) -> None:
        _write_test_file(tmp_path, "a.test.js", pollutes=False)
        _write_test_file(tmp_path, "b.test.js", pollutes=True)
        _write_test_file(tmp_path, "c.test.js", pollutes=False)

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
                "--mode", "bisect-prefix",
                "--prefix-length", "2",
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 1
        assert "reproduces the pollution" in result.stdout

    def test_prefix_clean(self, tmp_path: Path) -> None:
        _write_test_file(tmp_path, "a.test.js", pollutes=False)
        _write_test_file(tmp_path, "b.test.js", pollutes=True)

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
                "--mode", "bisect-prefix",
                "--prefix-length", "1",
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 0
        assert "is clean" in result.stdout

    def test_bisect_requires_prefix_length(self, tmp_path: Path) -> None:
        _write_test_file(tmp_path, "a.test.js", pollutes=False)

        result = _run(
            [
                "--test-dir", str(tmp_path),
                "--check-path", ".pollution-marker",
                "--pattern", "*.test.js",
                "--test-command", _command_for("{test}"),
                "--mode", "bisect-prefix",
            ],
            cwd=tmp_path,
        )
        assert result.returncode == 2
        assert "requires --prefix-length" in result.stderr

    def test_scan_mode_is_not_described_as_bisection(self) -> None:
        help_text = " ".join(SCRIPT.read_text(encoding="utf-8").lower().split())
        assert "linear scan, not a bisection" in help_text
