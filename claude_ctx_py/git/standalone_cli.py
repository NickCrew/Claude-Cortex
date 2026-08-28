"""Standalone ``cortex-git`` command-line interface.

This module depends only on the sibling Git package and the Python standard
library. The same source is packaged independently by ``packages/cortex-git``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, List, Optional

from .branch import git_branch_create, git_branch_switch
from .commit import git_commit
from .diagnostics import (
    break_cortex_lock,
    lock_status,
    recover_cortex_transaction,
    repository_status,
    transaction_dry_run,
)
from .patch import git_patch
from .push import git_push
from .run import resolve_repo_root
from .stash import git_stash_apply, git_stash_drop, git_stash_list, git_stash_save
from .worktree import (
    worktree_add,
    worktree_clear_base_dir,
    worktree_get_base_dir,
    worktree_list,
    worktree_prune,
    worktree_remove,
    worktree_set_base_dir,
)


def build_parser() -> argparse.ArgumentParser:
    """Build the dependency-free standalone parser."""
    parser = argparse.ArgumentParser(prog="cortex-git")
    sub = parser.add_subparsers(dest="command", required=True)

    status = sub.add_parser("status", help="Inspect repository transaction state")
    status.add_argument("--json", action="store_true")

    commit = sub.add_parser("commit", help="Commit complete intended files")
    commit.add_argument("message")
    commit.add_argument("files", nargs="+")
    commit.add_argument("--dry-run", action="store_true")
    commit.add_argument("--json", action="store_true")

    patch = sub.add_parser("patch", help="Commit intended patch hunks")
    patch.add_argument("message")
    patch.add_argument("files", nargs="+")
    patch.add_argument("--diff", action="append", required=True, dest="diff_files")
    patch.add_argument("--dry-run", action="store_true")
    patch.add_argument("--json", action="store_true")

    push = sub.add_parser("push", help="Push with protected-branch checks")
    push.add_argument("remote", nargs="?")
    push.add_argument("branch", nargs="?")
    push.add_argument("--force", action="store_true")

    stash = sub.add_parser("stash", help="Safe stash operations")
    stash_sub = stash.add_subparsers(dest="stash_command", required=True)
    stash_save = stash_sub.add_parser("save")
    stash_save.add_argument("message", nargs="?")
    stash_apply = stash_sub.add_parser("apply")
    stash_apply.add_argument("index", nargs="?", type=int, default=0)
    stash_sub.add_parser("list")
    stash_drop = stash_sub.add_parser("drop")
    stash_drop.add_argument("index", nargs="?", type=int, default=0)
    stash_drop.add_argument("--confirm", action="store_true", required=True)

    branch = sub.add_parser("branch", help="Safe branch operations")
    branch_sub = branch.add_subparsers(dest="branch_command", required=True)
    branch_create = branch_sub.add_parser("create")
    branch_create.add_argument("name")
    branch_create.add_argument("--from", dest="from_ref")
    branch_switch = branch_sub.add_parser("switch")
    branch_switch.add_argument("name")

    worktree = sub.add_parser("worktree", help="Ordinary Git worktree operations")
    worktree_sub = worktree.add_subparsers(dest="worktree_command", required=True)
    worktree_sub.add_parser("list")
    worktree_add_parser = worktree_sub.add_parser("add")
    worktree_add_parser.add_argument("branch")
    worktree_add_parser.add_argument("--path")
    worktree_add_parser.add_argument("--base")
    worktree_add_parser.add_argument("--force", action="store_true")
    worktree_remove_parser = worktree_sub.add_parser("remove")
    worktree_remove_parser.add_argument("target")
    worktree_remove_parser.add_argument("--force", action="store_true")
    worktree_prune_parser = worktree_sub.add_parser("prune")
    worktree_prune_parser.add_argument("--dry-run", action="store_true")
    worktree_prune_parser.add_argument("--verbose", action="store_true")
    worktree_dir_parser = worktree_sub.add_parser("dir")
    worktree_dir_parser.add_argument("path", nargs="?")
    worktree_dir_parser.add_argument("--clear", action="store_true")

    lock = sub.add_parser("lock", help="Inspect and recover transaction locks")
    lock_sub = lock.add_subparsers(dest="lock_command", required=True)
    lock_status_parser = lock_sub.add_parser("status")
    lock_status_parser.add_argument("--json", action="store_true")
    lock_break = lock_sub.add_parser("break")
    lock_break.add_argument("--confirm", action="store_true", required=True)
    lock_recover = lock_sub.add_parser("recover")
    lock_recover.add_argument("--confirm", action="store_true", required=True)
    return parser


def _emit(code: int, message: str) -> int:
    stream = sys.stdout if code == 0 else sys.stderr
    stream.write(message + "\n")
    return code


def _emit_json(code: int, value: Any) -> int:
    sys.stdout.write(json.dumps(value, indent=2, sort_keys=True) + "\n")
    return code


def _read_diffs(paths: List[str]) -> tuple[Optional[str], Optional[str]]:
    parts: List[str] = []
    for raw in paths:
        if raw == "-":
            if sys.stdin.isatty():
                return None, "--diff - requires piped input"
            parts.append(sys.stdin.read())
            continue
        try:
            parts.append(Path(raw).read_text(encoding="utf-8"))
        except OSError as exc:
            return None, f"Cannot read diff file: {exc}"
    return "\n".join(parts), None


def _repository() -> tuple[Optional[Path], Optional[str]]:
    return resolve_repo_root(Path.cwd())


def _mutation_json(
    operation: str,
    files: List[str],
    code: int,
    message: str,
    *,
    starting_head: str,
    repo_root: Path,
) -> Any:
    _status_code, status = repository_status(repo_root)
    recovery = status.get("recovery", {})
    artifacts = []
    if recovery.get("present"):
        artifacts = [
            item
            for item in (
                recovery.get("path"),
                recovery.get("prepared_index"),
                recovery.get("reconcile_index"),
            )
            if item
        ]
    return {
        "schema_version": 1,
        "operation": operation,
        "repository_root": str(repo_root),
        "active_index": status.get("active_index", ""),
        "starting_head": starting_head,
        "ending_head": status.get("head", ""),
        "intended_paths": files,
        "outcome": (
            "committed"
            if code == 0
            else "recovery_required" if code == 2 else "rolled_back"
        ),
        "exit_code": code,
        "message": message,
        "cleanup_complete": status.get("cleanup_complete", False),
        "recovery_artifacts": artifacts,
    }


def main(argv: Optional[List[str]] = None) -> int:
    """Run the standalone CLI."""
    args = build_parser().parse_args(argv)
    command = args.command
    if command == "commit":
        if args.dry_run:
            repo, err = _repository()
            if err or repo is None:
                return _emit(1, err or "Not a git repository")
            code, result = transaction_dry_run(
                "commit", args.files, repo_root=repo, cwd=Path.cwd()
            )
            return (
                _emit_json(code, result)
                if args.json
                else _emit(
                    code,
                    "Dry run ready" if code == 0 else "; ".join(result["blockers"]),
                )
            )
        repo, err = _repository()
        if err or repo is None:
            return _emit(1, err or "Not a git repository")
        _status_code, before = repository_status(repo)
        code, message = git_commit(args.message, args.files, cwd=Path.cwd())
        if args.json:
            return _emit_json(
                code,
                _mutation_json(
                    "commit",
                    args.files,
                    code,
                    message,
                    starting_head=str(before.get("head", "")),
                    repo_root=repo,
                ),
            )
        return _emit(code, message)
    if command == "patch":
        if args.dry_run:
            repo, err = _repository()
            if err or repo is None:
                return _emit(1, err or "Not a git repository")
            content, diff_err = _read_diffs(args.diff_files)
            if diff_err or content is None:
                return _emit(1, diff_err or "Patch input is unavailable")
            code, result = transaction_dry_run(
                "patch",
                args.files,
                repo_root=repo,
                cwd=Path.cwd(),
                diff_content=content,
            )
            return (
                _emit_json(code, result)
                if args.json
                else _emit(
                    code,
                    "Dry run ready" if code == 0 else "; ".join(result["blockers"]),
                )
            )
        content, err = _read_diffs(args.diff_files)
        if err or content is None:
            return _emit(1, err or "Patch input is unavailable")
        repo, repo_err = _repository()
        if repo_err or repo is None:
            return _emit(1, repo_err or "Not a git repository")
        _status_code, before = repository_status(repo)
        code, message = git_patch(args.message, args.files, content, cwd=Path.cwd())
        if args.json:
            return _emit_json(
                code,
                _mutation_json(
                    "patch",
                    args.files,
                    code,
                    message,
                    starting_head=str(before.get("head", "")),
                    repo_root=repo,
                ),
            )
        return _emit(code, message)
    if command == "push":
        return _emit(*git_push(args.remote, args.branch, force=args.force))
    if command == "stash":
        if args.stash_command == "save":
            return _emit(*git_stash_save(args.message))
        if args.stash_command == "apply":
            return _emit(*git_stash_apply(args.index))
        if args.stash_command == "list":
            return _emit(*git_stash_list())
        return _emit(*git_stash_drop(args.index, confirm=args.confirm))
    if command == "branch":
        if args.branch_command == "create":
            return _emit(*git_branch_create(args.name, from_ref=args.from_ref))
        return _emit(*git_branch_switch(args.name))
    if command == "worktree":
        if args.worktree_command == "list":
            return _emit(*worktree_list())
        if args.worktree_command == "add":
            return _emit(
                *worktree_add(
                    args.branch, path=args.path, base=args.base, force=args.force
                )
            )
        if args.worktree_command == "remove":
            return _emit(*worktree_remove(args.target, force=args.force))
        if args.worktree_command == "prune":
            return _emit(*worktree_prune(dry_run=args.dry_run, verbose=args.verbose))
        if args.clear:
            return _emit(*worktree_clear_base_dir())
        if args.path:
            return _emit(*worktree_set_base_dir(args.path))
        base_dir, source, dir_err = worktree_get_base_dir()
        if dir_err:
            return _emit(1, dir_err)
        return _emit(0, f"{base_dir} ({source})")

    repo, err = _repository()
    if err or repo is None:
        return _emit(1, err or "Not a git repository")
    if command == "status":
        code, result = repository_status(repo)
        if args.json:
            return _emit_json(code, result)
        return _emit(
            code,
            f"HEAD {result.get('head') or '(unborn)'}; "
            f"cleanup {'complete' if result.get('cleanup_complete') else 'required'}",
        )
    if args.lock_command == "status":
        code, result = lock_status(repo)
        return (
            _emit_json(code, result)
            if args.json
            else _emit(
                code,
                f"Cortex lock {'present' if result['lock']['present'] else 'absent'}; "
                f"Git index lock "
                f"{'present' if result['git_index_lock']['present'] else 'absent'}",
            )
        )
    if args.lock_command == "break":
        return _emit(*break_cortex_lock(repo, confirm=args.confirm))
    return _emit(*recover_cortex_transaction(repo, confirm=args.confirm))


if __name__ == "__main__":
    raise SystemExit(main())
