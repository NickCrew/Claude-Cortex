"""Hunk-level atomic stage-and-commit via diff application.

Patch hunks are prepared and committed through an isolated index while the
active index remains available to Tower and ordinary Git workflows.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from .commit import _emit_warnings, _validate_inputs, _verify_files_exist
from .run import resolve_repo_root
from .transaction import TransactionOutcome, commit_patch
from .validate import check_atomicity, validate_commit_message


def git_patch(
    message: str,
    files: List[str],
    diff_content: str,
    *,
    force_lock: bool = False,
    cwd: Optional[Path] = None,
) -> Tuple[int, str]:
    """Apply a diff to the index and commit atomically.

    Returns ``(exit_code, result_message)``.

    The patch is applied to an isolated index.  Existing staging on intended
    paths is rejected before mutation; unrelated staging is fingerprinted and
    verified after the commit.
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

    if not diff_content or not diff_content.strip():
        return 1, "Error: Patch input is empty"

    # 2. Advisory warnings
    _emit_warnings(validate_commit_message(message))
    _emit_warnings(check_atomicity(message, files))

    temp_dir = Path.home() / "tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(
        mode="w",
        suffix=".diff",
        delete=False,
        encoding="utf-8",
        # Keep LF endings; Windows text mode would rewrite them to CRLF.
        newline="",
        dir=temp_dir,
    )
    try:
        tmp.write(diff_content)
        if not diff_content.endswith("\n"):
            tmp.write("\n")
        tmp.close()

        result = commit_patch(
            message,
            files,
            Path(tmp.name),
            repo_root=repo_root,
            cwd=work_cwd,
            force_lock=force_lock,
        )
        if result.outcome is TransactionOutcome.COMMITTED:
            return 0, result.message
        return result.exit_code, result.message

    finally:
        Path(tmp.name).unlink(missing_ok=True)
