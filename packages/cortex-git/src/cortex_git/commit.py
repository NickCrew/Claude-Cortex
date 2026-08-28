"""Whole-file atomic stage-and-commit.

Ports the safe commit workflow from ``bin/committer``.  Full-file
commits use an isolated index, Cortex locking, and atomic ref publication so
unrelated staged content (Tower, raw ``git add``) is left untouched.
"""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from .run import resolve_repo_root, run_git
from .transaction import (
    TransactionOutcome,
    canonicalize_repo_path,
    commit_full_files,
    literal_pathspec,
)
from .validate import check_atomicity, validate_commit_message


def _emit_warnings(warnings: List[str]) -> None:
    for w in warnings:
        sys.stderr.write(f"Warning: {w}\n")


def _validate_inputs(
    message: str,
    files: List[str],
    cwd: Path,
) -> Optional[str]:
    """Return an error string if inputs are invalid, else ``None``."""
    if not message or not message.strip():
        return "Commit message must not be empty"

    if os.path.exists(os.path.join(str(cwd), message)):
        return (
            f'First argument looks like a file path ("{message}"); '
            "provide the commit message first"
        )

    if not files:
        return "At least one file is required"

    for f in files:
        if f == ".":
            return '"." is not allowed; list specific paths instead'
        candidate = Path(f) if os.path.isabs(f) else cwd / f
        try:
            is_directory = stat.S_ISDIR(candidate.lstat().st_mode)
        except OSError:
            is_directory = False
        if is_directory:
            return f'"{f}" is a directory; list specific files instead'

    return None


def _verify_files_exist(
    files: List[str],
    cwd: Path,
    repo_root: Path,
) -> Optional[str]:
    """Verify each file exists on disk, in the index, or in HEAD (deletions)."""
    for f in files:
        full = Path(f) if os.path.isabs(f) else cwd / f
        # lexists so a broken symlink is still a commitable path.
        if os.path.lexists(str(full)):
            continue
        # Allow staging deletions: check index then HEAD.
        repo_path, path_err = canonicalize_repo_path(
            f,
            cwd=cwd,
            repo_root=repo_root,
        )
        if path_err or repo_path is None:
            return path_err or f"File not found: {f}"
        literal = literal_pathspec(repo_path)
        code, out, _err = run_git(["ls-files", "-z", "--", literal], cwd)
        if code == 0 and repo_path in {item for item in out.split("\0") if item}:
            continue
        code2, out2, _err2 = run_git(["cat-file", "-t", f"HEAD:{repo_path}"], cwd)
        if code2 == 0 and out2.strip() in {"blob", "commit"}:
            continue
        return f"File not found: {f}"
    return None


def git_commit(
    message: str,
    files: List[str],
    *,
    force_lock: bool = False,
    cwd: Optional[Path] = None,
) -> Tuple[int, str]:
    """Stage files and commit atomically.

    Returns ``(exit_code, result_message)``.

    The pipeline:
    1. Validate inputs
    2. Warn on message format / atomicity issues (never blocks)
    3. Commit through a Cortex-locked native ``git commit --only``

    ``force_lock`` recovers a stale Cortex lock for this repository and
    active index.  It never deletes Git's ``index.lock``.
    """
    repo_root, err = resolve_repo_root(cwd)
    if err or repo_root is None:
        return 1, err or "Not a git repository"

    work_cwd = cwd or repo_root

    # 1. Validate inputs
    input_err = _validate_inputs(message, files, work_cwd)
    if input_err:
        return 1, f"Error: {input_err}"

    file_err = _verify_files_exist(files, work_cwd, repo_root)
    if file_err:
        return 1, f"Error: {file_err}"

    # 2. Advisory warnings
    _emit_warnings(validate_commit_message(message))
    _emit_warnings(check_atomicity(message, files))

    # 3. Cortex-locked native --only commit
    result = commit_full_files(
        message,
        files,
        repo_root=repo_root,
        cwd=work_cwd,
        force_lock=force_lock,
    )
    if result.outcome is TransactionOutcome.COMMITTED:
        return 0, f'Committed "{message}" with {len(files)} file(s)'
    return result.exit_code, result.message
