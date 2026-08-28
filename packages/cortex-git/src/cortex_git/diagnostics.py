"""Machine-readable status, dry-run, lock, and recovery diagnostics."""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .run import run_git
from .transaction import (
    OwnerLiveness,
    _unfinished_git_operation,
    acquire_cortex_lock,
    canonicalize_repo_paths,
    check_pid_liveness,
    cleanup_temp_index,
    cortex_lock_path,
    current_hostname,
    create_temp_index,
    literal_pathspec,
    fingerprint_index,
    initialize_temp_index,
    isolated_git_env,
    load_cortex_lock_payload,
    load_transaction_journal,
    recover_transaction,
    release_cortex_lock,
    resolve_active_index,
    transaction_journal_path,
)

DIAGNOSTICS_SCHEMA_VERSION = 1


def _head(repo_root: Path) -> Tuple[str, str]:
    code, out, _err = run_git(["rev-parse", "--verify", "HEAD"], repo_root)
    oid = out.strip() if code == 0 else ""
    code, out, _err = run_git(["symbolic-ref", "-q", "HEAD"], repo_root)
    ref = out.strip() if code == 0 else ""
    return oid, ref


def _staged_count(repo_root: Path) -> int:
    code, out, _err = run_git(["diff", "--cached", "--name-only", "-z"], repo_root)
    if code != 0:
        return 0
    return len([item for item in out.split("\0") if item])


def lock_status(repo_root: Path) -> Tuple[int, Dict[str, Any]]:
    """Return versioned Cortex lock and recovery-journal status."""
    active_index, err = resolve_active_index(repo_root)
    if err or active_index is None:
        return 1, {
            "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
            "error": err or "Failed to resolve git index",
        }
    lock_path = cortex_lock_path(active_index)
    journal_path = transaction_journal_path(active_index)
    git_lock_path = active_index.with_name(active_index.name + ".lock")
    lock: Dict[str, Any] = {"path": str(lock_path), "present": lock_path.exists()}
    if lock_path.exists():
        payload, payload_err = load_cortex_lock_payload(lock_path)
        lock["valid"] = payload_err is None
        if payload is not None:
            liveness = OwnerLiveness.UNKNOWN
            if payload["hostname"] == current_hostname():
                liveness = check_pid_liveness(payload["pid"])
            lock.update(
                {
                    "schema_version": payload["schema_version"],
                    "pid": payload["pid"],
                    "hostname": payload["hostname"],
                    "created_at": payload["created_at"],
                    "owner_liveness": liveness.value,
                }
            )
        if payload_err:
            lock["error"] = payload_err

    recovery: Dict[str, Any] = {
        "path": str(journal_path),
        "present": journal_path.exists(),
    }
    if journal_path.exists():
        journal, journal_err = load_transaction_journal(journal_path)
        recovery["valid"] = journal_err is None
        if journal is not None:
            recovery.update(
                {
                    "transaction_id": journal["transaction_id"],
                    "phase": journal["phase"],
                    "commit_oid": journal["commit_oid"],
                    "starting_ref": journal["starting_ref"],
                    "prepared_index": journal["prepared_index"],
                    "reconcile_index": journal["reconcile_index"],
                    "reconcile_fingerprint": journal["reconcile_fingerprint"],
                }
            )
        if journal_err:
            recovery["error"] = journal_err

    return 0, {
        "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
        "repository_root": str(repo_root),
        "active_index": str(active_index),
        "git_index_lock": {
            "path": str(git_lock_path),
            "present": git_lock_path.exists(),
        },
        "lock": lock,
        "recovery": recovery,
    }


def repository_status(repo_root: Path) -> Tuple[int, Dict[str, Any]]:
    """Return versioned ordinary-Git and Cortex transaction status."""
    code, status = lock_status(repo_root)
    if code != 0:
        return code, status
    head_oid, head_ref = _head(repo_root)
    status.update(
        {
            "head": head_oid,
            "head_ref": head_ref,
            "staged_change_count": _staged_count(repo_root),
            "cleanup_complete": not status["lock"]["present"]
            and not status["recovery"]["present"]
            and not status["git_index_lock"]["present"],
        }
    )
    return 0, status


def transaction_dry_run(
    operation: str,
    files: List[str],
    *,
    repo_root: Path,
    cwd: Path,
    diff_content: Optional[str] = None,
) -> Tuple[int, Dict[str, Any]]:
    """Inspect transaction preconditions without acquiring locks or mutating Git."""
    active_index, err = resolve_active_index(repo_root)
    paths, path_err = canonicalize_repo_paths(files, cwd=cwd, repo_root=repo_root)
    if err or active_index is None or path_err or paths is None:
        return 1, {
            "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
            "operation": operation,
            "outcome": "rejected",
            "error": err or path_err or "Failed to inspect transaction",
        }
    head_oid, head_ref = _head(repo_root)
    unfinished = _unfinished_git_operation(repo_root)
    journal_path = transaction_journal_path(active_index)
    lock_path = cortex_lock_path(active_index)
    blockers: List[str] = []
    if unfinished:
        blockers.append(f"unfinished Git {unfinished}")
    if lock_path.exists():
        blockers.append("Cortex transaction lock is present")
    if active_index.with_name(active_index.name + ".lock").exists():
        blockers.append("Git index lock is present")
    if journal_path.exists():
        blockers.append("transaction recovery journal is present")
    specs = [literal_pathspec(path) for path in paths]
    if operation == "commit":
        staged_code, _out, _err = run_git(
            ["diff", "--cached", "--quiet", "--", *specs], repo_root
        )
        unstaged_code, _out, _err = run_git(
            ["diff", "--quiet", "--", *specs], repo_root
        )
        if staged_code == 1 and unstaged_code == 1:
            blockers.append("intended paths contain both staged and unstaged changes")
    elif operation == "patch":
        overlap_code, _out, _err = run_git(
            ["diff", "--cached", "--quiet", "--", *specs], repo_root
        )
        if overlap_code == 1:
            blockers.append("intended patch paths already contain staged changes")
        if diff_content is None or not diff_content.strip():
            blockers.append("patch content was not supplied for validation")
        else:
            patch_err = _validate_patch_dry_run(
                repo_root, active_index, set(paths), diff_content
            )
            if patch_err:
                blockers.append(patch_err)
    return (1 if blockers else 0), {
        "schema_version": DIAGNOSTICS_SCHEMA_VERSION,
        "operation": operation,
        "outcome": "rejected" if blockers else "ready",
        "repository_root": str(repo_root),
        "active_index": str(active_index),
        "starting_head": head_oid,
        "starting_head_ref": head_ref,
        "starting_index_fingerprint": fingerprint_index(active_index),
        "intended_paths": paths,
        "unrelated_staged_change_count": _staged_count(repo_root),
        "blockers": blockers,
        "cleanup_complete": True,
        "recovery_artifacts": [],
    }


def _validate_patch_dry_run(
    repo_root: Path,
    active_index: Path,
    allowed: set[str],
    diff_content: str,
) -> Optional[str]:
    """Apply a patch to a disposable index and verify its exact path set."""
    temp_index, temp_err = create_temp_index(active_index)
    if temp_err or temp_index is None:
        return temp_err or "failed to create dry-run index"
    patch_path: Optional[Path] = None
    try:
        env = isolated_git_env(temp_index)
        init_err = initialize_temp_index(repo_root, env)
        if init_err:
            return init_err
        temp_dir = Path.home() / "tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".diff",
            delete=False,
            encoding="utf-8",
            dir=temp_dir,
        )
        try:
            handle.write(diff_content)
            if not diff_content.endswith("\n"):
                handle.write("\n")
            patch_path = Path(handle.name)
        finally:
            handle.close()
        code, out, err = run_git(
            ["apply", "--cached", "--", str(patch_path)], repo_root, env=env
        )
        if code != 0:
            return f"patch does not apply: {(err or out).strip()}"
        code, out, err = run_git(
            ["diff", "--cached", "--name-only", "-z"], repo_root, env=env
        )
        if code != 0:
            return f"failed to inspect patch paths: {(err or out).strip()}"
        unexpected = sorted(
            path for path in out.split("\0") if path and path not in allowed
        )
        if unexpected:
            return f"patch contains unexpected path {unexpected[0]}"
        if not any(out.split("\0")):
            return "patch does not stage any paths"
        return None
    finally:
        cleanup_temp_index(temp_index)
        if patch_path is not None:
            patch_path.unlink(missing_ok=True)


def break_cortex_lock(
    repo_root: Path,
    *,
    confirm: bool = False,
) -> Tuple[int, str]:
    """Break only a confirmed stale Cortex lock with no pending recovery."""
    active_index, err = resolve_active_index(repo_root)
    if err or active_index is None:
        return 1, err or "Failed to resolve git index"
    lock_path = cortex_lock_path(active_index)
    if not lock_path.exists():
        return 0, "No Cortex transaction lock is present"
    if transaction_journal_path(active_index).exists():
        return 2, "A recovery journal is present; run lock recover instead"
    if not confirm:
        return 1, "Lock break requires --confirm"
    acquired, acquire_err = acquire_cortex_lock(
        repo_root=repo_root,
        active_index=active_index,
        force=True,
    )
    if acquire_err or acquired is None:
        return 1, acquire_err or "Cortex transaction lock could not be replaced"
    release_cortex_lock(acquired)
    return 0, f"Removed confirmed stale Cortex transaction lock: {lock_path}"


def recover_cortex_transaction(
    repo_root: Path,
    *,
    confirm: bool = False,
) -> Tuple[int, str]:
    """Public diagnostic adapter for durable transaction recovery."""
    return recover_transaction(repo_root, confirm=confirm)
