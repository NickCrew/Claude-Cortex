"""Unit and real-Git tests for claude_ctx_py.git.commit."""

from __future__ import annotations

import json
import multiprocessing
import os
import signal
import stat
import subprocess
import sys
import time
from pathlib import Path
from typing import List, Optional
from unittest.mock import patch

import pytest

from claude_ctx_py.git.commit import git_commit
from claude_ctx_py.git.transaction import (
    CORTEX_LOCK_SCHEMA_VERSION,
    TransactionOutcome,
    TransactionResult,
    acquire_cortex_lock,
    cortex_lock_path,
    current_hostname,
    recover_transaction,
    resolve_active_index,
)

_MOD = "claude_ctx_py.git.commit"
_TX = "claude_ctx_py.git.transaction"


def _git(
    *args: str,
    cwd: Path,
    check: bool = True,
    env: Optional[dict] = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=check,
        capture_output=True,
        text=True,
        env=env,
    )


def _init_repo(path: Path, *, enable_hooks: bool = False) -> Path:
    _git("init", "-q", cwd=path)
    _git("config", "user.email", "test@example.com", cwd=path)
    _git("config", "user.name", "Test User", cwd=path)
    _git("config", "commit.gpgsign", "false", cwd=path)
    hooks = path / ".git" / "hooks"
    if enable_hooks:
        hooks.mkdir(parents=True, exist_ok=True)
        _git("config", "core.hooksPath", str(hooks), cwd=path)
    else:
        dummy = path / ".git" / "no-hooks"
        dummy.mkdir(parents=True, exist_ok=True)
        _git("config", "core.hooksPath", str(dummy), cwd=path)
    return path


def _write_hook(repo: Path, name: str, body: str) -> Path:
    hook = repo / ".git" / "hooks" / name
    hook.parent.mkdir(parents=True, exist_ok=True)
    hook.write_text(body)
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)
    return hook


def _cached_binary_diff(repo: Path, path: str) -> bytes:
    result = subprocess.run(
        ["git", "diff", "--cached", "--binary", "--", path],
        cwd=str(repo),
        check=True,
        capture_output=True,
    )
    return result.stdout


def _index_bytes(repo: Path) -> bytes:
    index = repo / ".git" / "index"
    if not index.is_file():
        return b""
    return index.read_bytes()


def _head_sha(repo: Path) -> str:
    result = _git("rev-parse", "HEAD", cwd=repo, check=False)
    if result.returncode != 0:
        return ""
    return result.stdout.strip()


def _cortex_artifacts(repo: Path) -> List[Path]:
    git_dir = repo / ".git"
    if not git_dir.is_dir():
        return []
    found: List[Path] = []
    for path in git_dir.iterdir():
        if ".cortex" in path.name or path.name == "index.lock":
            found.append(path)
    return found


def _recovery_journal(repo: Path) -> dict:
    journals = list((repo / ".git").glob("index.cortex-transaction.json"))
    assert len(journals) == 1
    return json.loads(journals[0].read_text(encoding="utf-8"))


def _can_create_symlink(path: Path) -> bool:
    target = path / "symlink-target"
    target.write_text("target")
    link = path / "symlink-probe"
    try:
        link.symlink_to("symlink-target")
    except (OSError, NotImplementedError):
        return False
    return True


@pytest.mark.unit
class TestGitCommit:
    @patch(f"{_MOD}.commit_full_files")
    @patch(f"{_MOD}.resolve_repo_root", return_value=(Path("/repo"), None))
    def test_success(self, _root, mock_tx, tmp_path):
        f = tmp_path / "file.py"
        f.write_text("x")
        mock_tx.return_value = TransactionResult(
            outcome=TransactionOutcome.COMMITTED,
            exit_code=0,
            message='Committed "fix: bug" with 1 file(s)',
        )
        code, msg = git_commit("fix: bug", [str(f)], cwd=tmp_path)
        assert code == 0
        assert "Committed" in msg
        mock_tx.assert_called_once()

    @patch(f"{_MOD}.resolve_repo_root", return_value=(Path("/repo"), None))
    def test_empty_message(self, _root):
        code, msg = git_commit("", ["file.py"])
        assert code == 1
        assert "empty" in msg.lower()

    @patch(f"{_MOD}.resolve_repo_root", return_value=(Path("/repo"), None))
    def test_no_files(self, _root):
        code, msg = git_commit("fix: bug", [])
        assert code == 1

    @patch(f"{_MOD}.resolve_repo_root", return_value=(Path("/repo"), None))
    def test_dot_rejected(self, _root):
        code, msg = git_commit("fix: bug", ["."])
        assert code == 1
        assert '"."' in msg

    @patch(f"{_MOD}.commit_full_files")
    @patch(f"{_MOD}.resolve_repo_root", return_value=(Path("/repo"), None))
    def test_no_staged_changes(self, _root, mock_tx, tmp_path):
        f = tmp_path / "file.py"
        f.write_text("x")
        mock_tx.return_value = TransactionResult(
            outcome=TransactionOutcome.ROLLED_BACK,
            exit_code=1,
            message="No staged changes detected for: file.py",
        )
        code, msg = git_commit("fix: bug", [str(f)], cwd=tmp_path)
        assert code == 1
        assert "no staged" in msg.lower()

    @patch(f"{_MOD}.commit_full_files")
    @patch(f"{_MOD}.resolve_repo_root", return_value=(Path("/repo"), None))
    def test_commit_failure(self, _root, mock_tx, tmp_path):
        f = tmp_path / "file.py"
        f.write_text("x")
        mock_tx.return_value = TransactionResult(
            outcome=TransactionOutcome.ROLLED_BACK,
            exit_code=1,
            message="Commit failed: something went wrong",
        )
        code, msg = git_commit("fix: bug", [str(f)], cwd=tmp_path)
        assert code == 1
        assert "Commit failed" in msg

    @patch(f"{_MOD}.commit_full_files")
    @patch(f"{_MOD}.resolve_repo_root", return_value=(Path("/repo"), None))
    def test_force_lock_is_forwarded_to_transaction(self, _root, mock_tx, tmp_path):
        f = tmp_path / "file.py"
        f.write_text("x")
        mock_tx.return_value = TransactionResult(
            outcome=TransactionOutcome.COMMITTED,
            exit_code=0,
            message='Committed "fix: bug" with 1 file(s)',
        )
        code, msg = git_commit("fix: bug", [str(f)], force_lock=True, cwd=tmp_path)
        assert code == 0
        assert "Committed" in msg
        mock_tx.assert_called_once()
        assert mock_tx.call_args.kwargs.get("force_lock") is True

    @patch(f"{_MOD}.resolve_repo_root", return_value=(None, "Not a git repository"))
    def test_not_in_repo(self, _root):
        code, msg = git_commit("fix: bug", ["file.py"])
        assert code == 1
        assert "git" in msg.lower() or "repository" in msg.lower()

    @patch(f"{_MOD}.run_git")
    @patch(f"{_MOD}.resolve_repo_root")
    def test_file_not_found(self, _root, mock_run, tmp_path):
        _root.return_value = (tmp_path, None)
        # File doesn't exist on disk, not in index, not in HEAD
        mock_run.side_effect = [
            (1, "", ""),  # ls-files --error-unmatch
            (1, "", ""),  # cat-file -e HEAD:file
        ]
        code, msg = git_commit("fix: bug", ["nonexistent.py"], cwd=tmp_path)
        assert code == 1
        assert "not found" in msg.lower()


@pytest.mark.unit
class TestGitCommitRealGit:
    """Real-Git coverage for the transactional full-file commit path."""

    def test_preserves_unrelated_staged_text_exactly(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("intended-v1\n")
        unrelated.write_text("unrelated-v1\n")
        _git("add", "--", "intended.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        intended.write_text("intended-v2\n")
        unrelated.write_text("unrelated-v2\n")
        _git("add", "--", "unrelated.txt", cwd=repo)
        before = _cached_binary_diff(repo, "unrelated.txt")
        assert before

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 0, msg
        assert "Committed" in msg

        after = _cached_binary_diff(repo, "unrelated.txt")
        assert after == before
        committed = _git("show", "HEAD:intended.txt", cwd=repo).stdout
        assert committed == "intended-v2\n"
        # Intended path must not remain reverse-staged.
        assert _cached_binary_diff(repo, "intended.txt") == b""
        assert _cortex_artifacts(repo) == []

    def test_failed_pre_commit_preserves_index_and_head(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("a1\n")
        unrelated.write_text("b1\n")
        _git("add", "--", "intended.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        intended.write_text("a2\n")
        unrelated.write_text("b2\n")
        _git("add", "--", "unrelated.txt", cwd=repo)
        _write_hook(repo, "pre-commit", "#!/bin/sh\nexit 1\n")

        head_before = _head_sha(repo)
        index_before = _index_bytes(repo)
        cached_before = _cached_binary_diff(repo, "unrelated.txt")

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 1, msg
        assert "Commit failed" in msg
        assert _head_sha(repo) == head_before
        assert _index_bytes(repo) == index_before
        assert _cached_binary_diff(repo, "unrelated.txt") == cached_before
        assert _cortex_artifacts(repo) == []

    def test_commit_hooks_run_in_order(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")

        _write_hook(
            repo,
            "pre-commit",
            "#!/bin/sh\n"
            'echo pre >> "$(git rev-parse --show-toplevel)/hook-pre.txt"\n'
            "exit 0\n",
        )
        _write_hook(
            repo,
            "prepare-commit-msg",
            "#!/bin/sh\n"
            'echo prepare >> "$(git rev-parse --show-toplevel)/hook-order.txt"\n'
            'printf "\\nprepared trailer\\n" >> "$1"\n',
        )
        _write_hook(
            repo,
            "commit-msg",
            "#!/bin/sh\n"
            'echo commit-msg >> "$(git rev-parse --show-toplevel)/hook-order.txt"\n'
            'echo msg >> "$(git rev-parse --show-toplevel)/hook-msg.txt"\n'
            "exit 0\n",
        )

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 0, msg
        assert (repo / "hook-pre.txt").read_text() == "pre\n"
        assert (repo / "hook-msg.txt").read_text() == "msg\n"
        assert (repo / "hook-order.txt").read_text() == "prepare\ncommit-msg\n"
        assert "prepared trailer" in _git("log", "-1", "--format=%B", cwd=repo).stdout
        assert _cortex_artifacts(repo) == []

    def test_post_commit_hook_uses_reconciled_active_index(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        post = repo / "post.txt"
        intended.write_text("v1\n")
        post.write_text("v1\n")
        _git("add", "--", "intended.txt", "post.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")
        post.write_text("post-v2\n")
        _write_hook(
            repo,
            "post-commit",
            "#!/bin/sh\n"
            'test -z "${GIT_INDEX_FILE+x}" || exit 9\n'
            "git add -- post.txt\n",
        )

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 0, msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        assert b"post-v2" in _cached_binary_diff(repo, "post.txt")
        assert _cortex_artifacts(repo) == []

    @pytest.mark.parametrize(
        ("git_path", "is_directory"),
        [
            ("MERGE_HEAD", False),
            ("CHERRY_PICK_HEAD", False),
            ("REVERT_HEAD", False),
            ("rebase-merge", True),
            ("rebase-apply", True),
            ("sequencer", True),
        ],
    )
    def test_unfinished_git_operation_is_rejected(
        self, tmp_path: Path, git_path: str, is_directory: bool
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")
        marker = repo / ".git" / git_path
        if is_directory:
            marker.mkdir()
        else:
            marker.write_text(_head_sha(repo) + "\n", encoding="utf-8")

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "unfinished Git" in msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v1\n"
        assert _cortex_artifacts(repo) == []

    def test_hook_cannot_widen_commit_beyond_intended_paths(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        extra = repo / "extra.txt"
        intended.write_text("v1\n")
        extra.write_text("v1\n")
        _git("add", "--", "intended.txt", "extra.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        intended.write_text("v2\n")
        extra.write_text("v2\n")
        head_before = _head_sha(repo)
        index_before = _index_bytes(repo)
        _write_hook(repo, "pre-commit", "#!/bin/sh\ngit add -- extra.txt\n")

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "pre-commit hook changed" in msg
        assert _head_sha(repo) == head_before
        assert _index_bytes(repo) == index_before
        assert intended.read_text() == "v2\n"
        assert extra.read_text() == "v2\n"
        assert _cortex_artifacts(repo) == []

    def test_full_working_tree_file_with_mixed_hunks(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "mixed.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("line1\nline2\n")
        unrelated.write_text("keep-v1\n")
        _git("add", "--", "mixed.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        intended.write_text("LINE1-staged\nline2\n")
        _git("add", "--", "mixed.txt", cwd=repo)
        intended.write_text("LINE1-staged\nLINE2-unstaged\n")
        unrelated.write_text("keep-v2\n")
        _git("add", "--", "unrelated.txt", cwd=repo)
        before = _cached_binary_diff(repo, "unrelated.txt")

        head_before = _head_sha(repo)
        intended_before = _cached_binary_diff(repo, "mixed.txt")
        worktree_before = intended.read_text()

        code, msg = git_commit("fix: mixed", ["mixed.txt"], cwd=repo)

        assert code == 1
        assert "both staged and unstaged" in msg
        assert _head_sha(repo) == head_before
        assert _cached_binary_diff(repo, "unrelated.txt") == before
        assert _cached_binary_diff(repo, "mixed.txt") == intended_before
        assert intended.read_text() == worktree_before

    def test_literal_pathspec_metacharacters(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        special = repo / "foo[bar].txt"
        decoy = repo / "fooxbar.txt"
        special.write_text("special-v1\n")
        decoy.write_text("decoy-v1\n")
        _git("add", "--", ":(literal)foo[bar].txt", "fooxbar.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        special.write_text("special-v2\n")
        decoy.write_text("decoy-v2\n")

        code, msg = git_commit("fix: special", ["foo[bar].txt"], cwd=repo)
        assert code == 0, msg
        assert _git("show", "HEAD:foo[bar].txt", cwd=repo).stdout == "special-v2\n"
        assert _git("show", "HEAD:fooxbar.txt", cwd=repo).stdout == "decoy-v1\n"

    def test_literal_pathspec_deletion_is_committable(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        special = repo / "weird[1].txt"
        special.write_text("gone\n")
        _git("add", "--", ":(literal)weird[1].txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        special.unlink()

        code, msg = git_commit("fix: delete weird", ["weird[1].txt"], cwd=repo)
        assert code == 0, msg
        assert "File not found" not in msg
        assert "Committed" in msg

        missing = _git("cat-file", "-e", "HEAD:weird[1].txt", cwd=repo, check=False)
        assert missing.returncode != 0
        assert _cortex_artifacts(repo) == []

    def test_absolute_path_staged_deletion_is_committable(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        deleted = repo / "absolute-delete.txt"
        deleted.write_text("gone\n")
        _git("add", "--", "absolute-delete.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        deleted.unlink()
        _git("add", "--", "absolute-delete.txt", cwd=repo)

        code, msg = git_commit(
            "fix: delete absolute path",
            [str(deleted)],
            cwd=repo,
        )

        assert code == 0, msg
        missing = _git(
            "cat-file",
            "-e",
            "HEAD:absolute-delete.txt",
            cwd=repo,
            check=False,
        )
        assert missing.returncode != 0
        assert _cortex_artifacts(repo) == []

    @pytest.mark.parametrize("absolute", [False, True])
    def test_deleted_directory_path_is_rejected(
        self, tmp_path: Path, absolute: bool
    ) -> None:
        repo = _init_repo(tmp_path)
        deleted = repo / "gone"
        deleted.mkdir()
        (deleted / "a.txt").write_text("a\n", encoding="utf-8")
        (deleted / "b.txt").write_text("b\n", encoding="utf-8")
        _git("add", "--", "gone/a.txt", "gone/b.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        (deleted / "a.txt").unlink()
        (deleted / "b.txt").unlink()
        deleted.rmdir()
        requested = str(deleted) if absolute else "gone"
        head_before = _head_sha(repo)
        index_before = _index_bytes(repo)

        code, msg = git_commit("fix: remove directory", [requested], cwd=repo)

        assert code == 1
        assert "File not found" in msg
        assert _head_sha(repo) == head_before
        assert _index_bytes(repo) == index_before
        assert _cortex_artifacts(repo) == []

    def test_commit_from_subdirectory(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        sub = repo / "pkg"
        sub.mkdir()
        target = sub / "mod.py"
        target.write_text("v1\n")
        _git("add", "--", "pkg/mod.py", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        target.write_text("v2\n")

        code, msg = git_commit("fix: mod", ["mod.py"], cwd=sub)
        assert code == 0, msg
        assert _git("show", "HEAD:pkg/mod.py", cwd=repo).stdout == "v2\n"

    def test_unborn_repository_first_commit(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        first = repo / "first.txt"
        first.write_text("hello\n")
        code, msg = git_commit("feat: first", ["first.txt"], cwd=repo)
        assert code == 0, msg
        assert _git("show", "HEAD:first.txt", cwd=repo).stdout == "hello\n"
        assert _head_sha(repo)
        assert _cortex_artifacts(repo) == []

    def test_sha256_unborn_repository_when_supported(self, tmp_path: Path) -> None:
        result = _git("init", "-q", "--object-format=sha256", cwd=tmp_path, check=False)
        if result.returncode != 0:
            pytest.skip("installed Git does not support SHA-256 repositories")
        _git("config", "user.email", "test@example.com", cwd=tmp_path)
        _git("config", "user.name", "Test User", cwd=tmp_path)
        hooks = tmp_path / ".git" / "no-hooks"
        hooks.mkdir(parents=True, exist_ok=True)
        _git("config", "core.hooksPath", str(hooks), cwd=tmp_path)
        target = tmp_path / "first.txt"
        target.write_text("sha256\n")

        code, msg = git_commit("feat: sha256", ["first.txt"], cwd=tmp_path)

        assert code == 0, msg
        assert len(_head_sha(tmp_path)) == 64
        assert _git("show", "HEAD:first.txt", cwd=tmp_path).stdout == "sha256\n"

    def test_addition_deletion_and_binary(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        keep = repo / "keep.txt"
        doomed = repo / "doomed.txt"
        keep.write_text("keep\n")
        doomed.write_text("gone\n")
        _git("add", "--", "keep.txt", "doomed.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        added = repo / "added.txt"
        added.write_text("new\n")
        doomed.unlink()
        binary = repo / "blob.bin"
        binary.write_bytes(b"\x00\xff\xfe binary")

        code, msg = git_commit(
            "fix: mixed types",
            ["added.txt", "doomed.txt", "blob.bin"],
            cwd=repo,
        )
        assert code == 0, msg
        assert _git("show", "HEAD:added.txt", cwd=repo).stdout == "new\n"
        missing = _git("cat-file", "-e", "HEAD:doomed.txt", cwd=repo, check=False)
        assert missing.returncode != 0
        blob = subprocess.run(
            ["git", "show", "HEAD:blob.bin"],
            cwd=str(repo),
            check=True,
            capture_output=True,
        ).stdout
        assert blob == b"\x00\xff\xfe binary"

    def test_rename_commits_only_named_source_and_destination(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path)
        source = repo / "before.txt"
        unrelated = repo / "unrelated.txt"
        source.write_text("rename me\n")
        unrelated.write_text("v1\n")
        _git("add", "--", "before.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        source.rename(repo / "after.txt")
        unrelated.write_text("v2\n")

        code, msg = git_commit(
            "refactor: rename", ["before.txt", "after.txt"], cwd=repo
        )

        assert code == 0, msg
        changed = _git(
            "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD", cwd=repo
        )
        assert set(changed.stdout.splitlines()) == {"before.txt", "after.txt"}
        assert _git("show", "HEAD:unrelated.txt", cwd=repo).stdout == "v1\n"

    def test_symlink_when_supported(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        if not _can_create_symlink(repo):
            pytest.skip("platform cannot create symlinks")
        (repo / "target.txt").write_text("target\n")
        link = repo / "the-link"
        if not link.exists() and not link.is_symlink():
            link.symlink_to("target.txt")
        _git("add", "--", "target.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        code, msg = git_commit("feat: link", ["the-link"], cwd=repo)
        assert code == 0, msg
        mode = _git("ls-files", "-s", "--", "the-link", cwd=repo).stdout
        assert mode.startswith("120000")

    def test_dangling_symlink_is_committable(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        if not _can_create_symlink(repo):
            pytest.skip("platform cannot create symlinks")

        missing_target = "missing-target.txt"
        link = repo / "dangling-link"
        link.symlink_to(missing_target)
        assert link.is_symlink()
        assert not link.exists()

        code, msg = git_commit("feat: dangling", ["dangling-link"], cwd=repo)
        assert code == 0, msg
        assert "File not found" not in msg
        assert "Committed" in msg

        tree = _git("ls-tree", "HEAD", "--", "dangling-link", cwd=repo).stdout
        assert tree.startswith("120000")
        assert _git("show", "HEAD:dangling-link", cwd=repo).stdout == missing_target

    def test_symlink_to_directory_is_committable_as_a_link(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path)
        if not _can_create_symlink(repo):
            pytest.skip("platform cannot create symlinks")
        target = repo / "target-directory"
        target.mkdir()
        link = repo / "directory-link"
        link.symlink_to("target-directory")

        code, msg = git_commit("feat: directory link", ["directory-link"], cwd=repo)

        assert code == 0, msg
        assert (
            _git("show", "HEAD:directory-link", cwd=repo).stdout == "target-directory"
        )
        assert _cortex_artifacts(repo) == []

    def test_new_file_staging_failure_rolls_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        tracked = repo / "tracked.txt"
        tracked.write_text("v1\n")
        _git("add", "--", "tracked.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        new_file = repo / "new.txt"
        new_file.write_text("new-content\n")

        real_run_git = sys.modules[_TX].run_git

        def _fail_add(args, cwd=None, *, env=None):
            if args[:1] == ["add"]:
                return 1, "", "simulated add failure\n"
            return real_run_git(args, cwd, env=env)

        monkeypatch.setattr(f"{_TX}.run_git", _fail_add)

        head_before = _head_sha(repo)
        index_before = _index_bytes(repo)

        code, msg = git_commit("feat: new", ["new.txt"], cwd=repo)
        assert code == 1
        assert "Error staging files" in msg
        assert _head_sha(repo) == head_before
        assert _index_bytes(repo) == index_before
        assert new_file.read_text() == "new-content\n"
        assert _cortex_artifacts(repo) == []

    def test_failed_hook_restores_untracked_file_to_untracked_state(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        tracked = repo / "tracked.txt"
        unrelated = repo / "unrelated.txt"
        tracked.write_text("base\n")
        unrelated.write_text("base\n")
        _git("add", "--", "tracked.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        unrelated.write_text("staged\n")
        _git("add", "--", "unrelated.txt", cwd=repo)
        unrelated_before = _cached_binary_diff(repo, "unrelated.txt")
        index_before = _index_bytes(repo)
        head_before = _head_sha(repo)

        new_file = repo / "new.txt"
        new_file.write_text("new\n")
        _write_hook(repo, "pre-commit", "#!/bin/sh\nexit 1\n")

        code, msg = git_commit("feat: new", ["new.txt"], cwd=repo)

        assert code == 1
        assert "Commit failed" in msg
        assert _head_sha(repo) == head_before
        assert _index_bytes(repo) == index_before
        assert _cached_binary_diff(repo, "unrelated.txt") == unrelated_before
        assert _git("ls-files", "--", "new.txt", cwd=repo).stdout == ""
        assert new_file.read_text() == "new\n"
        assert _cortex_artifacts(repo) == []

    def test_outside_repo_path_releases_lock_and_preserves_state(
        self, tmp_path: Path
    ) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        _init_repo(repo)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        outside = tmp_path / "outside.txt"
        outside.write_text("outside\n")

        head_before = _head_sha(repo)
        index_before = _index_bytes(repo)

        code, msg = git_commit("fix: outside", [str(outside)], cwd=repo)
        assert code == 1
        assert "Path is outside the repository" in msg
        assert str(outside) in msg
        assert _head_sha(repo) == head_before
        assert _index_bytes(repo) == index_before
        assert _cortex_artifacts(repo) == []

        intended.write_text("v2\n")
        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 0, msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        assert _cortex_artifacts(repo) == []

    def test_never_deletes_git_index_lock_even_with_force(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")

        lock = repo / ".git" / "index.lock"
        lock.write_text("owned-by-git")
        code, msg = git_commit(
            "fix: intended",
            ["intended.txt"],
            force_lock=True,
            cwd=repo,
        )
        assert lock.exists()
        assert lock.read_text() == "owned-by-git"
        assert code != 0
        assert "Git index is busy" in msg
        assert _cortex_artifacts(repo) == [lock]

    def test_intervening_commit_on_unrequested_path_is_kept(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        other = repo / "other.txt"
        intended.write_text("intended-v1\n")
        other.write_text("other-v1\n")
        _git("add", "--", "intended.txt", "other.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("intended-v2\n")

        def _advance_unrequested(*, repo_root: Path, active_index: Path) -> None:
            del active_index
            other_path = repo_root / "other.txt"
            other_path.write_text("other-v2\n")
            _git("add", "--", "other.txt", cwd=repo_root)
            _git("commit", "-qm", "intervening", cwd=repo_root)

        monkeypatch.setattr(f"{_TX}.before_full_file_commit", _advance_unrequested)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 1
        assert "changed during the transaction" in msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "intended-v1\n"
        assert _git("show", "HEAD:other.txt", cwd=repo).stdout == "other-v2\n"
        assert _cortex_artifacts(repo) == []

    def test_intervening_commit_on_intended_path_is_not_overwritten(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("cortex-v2\n")

        def _advance_intended(*, repo_root: Path, active_index: Path) -> None:
            del active_index
            intended.write_text("external-v2\n")
            _git("add", "--", "intended.txt", cwd=repo_root)
            _git("commit", "-qm", "external", cwd=repo_root)

        monkeypatch.setattr(f"{_TX}.before_full_file_commit", _advance_intended)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "changed during the transaction" in msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "external-v2\n"
        assert _git("log", "-1", "--format=%s", cwd=repo).stdout.strip() == "external"
        assert _cortex_artifacts(repo) == []

    def test_intervening_index_change_is_preserved_and_rolled_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        external = repo / "external.txt"
        intended.write_text("v1\n")
        external.write_text("v1\n")
        _git("add", "--", "intended.txt", "external.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("cortex-v2\n")

        def _stage_external(*, repo_root: Path, active_index: Path) -> None:
            del active_index
            external.write_text("external-v2\n")
            _git("add", "--", "external.txt", cwd=repo_root)

        monkeypatch.setattr(f"{_TX}.before_full_file_commit", _stage_external)
        head_before = _head_sha(repo)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "external index state was preserved" in msg
        assert _head_sha(repo) == head_before
        assert b"external-v2" in _cached_binary_diff(repo, "external.txt")
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v1\n"
        assert _cortex_artifacts(repo) == []

    def test_intervening_unrelated_worktree_change_rolls_back(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("v1\n")
        unrelated.write_text("u1\n")
        _git("add", "--", "intended.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")

        def _change_unrelated(*, repo_root: Path, active_index: Path) -> None:
            del active_index
            (repo_root / "unrelated.txt").write_text("external\n")

        monkeypatch.setattr(f"{_TX}.before_full_file_commit", _change_unrelated)
        starting_head = _head_sha(repo)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "working-tree content changed" in msg
        assert _head_sha(repo) == starting_head
        assert unrelated.read_text() == "external\n"
        assert _cortex_artifacts(repo) == []

    def test_symbolic_head_switch_does_not_publish_to_sibling_branch(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        original_ref = _git("symbolic-ref", "HEAD", cwd=repo).stdout.strip()
        _git("branch", "sibling", cwd=repo)
        intended.write_text("cortex-v2\n")

        def _switch_branch(*, repo_root: Path, active_index: Path) -> None:
            del active_index
            _git("symbolic-ref", "HEAD", "refs/heads/sibling", cwd=repo_root)

        monkeypatch.setattr(f"{_TX}.before_full_file_commit", _switch_branch)
        starting_oid = _head_sha(repo)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "changed branches" in msg
        assert _git("rev-parse", original_ref, cwd=repo).stdout.strip() == starting_oid
        assert (
            _git("rev-parse", "refs/heads/sibling", cwd=repo).stdout.strip()
            == starting_oid
        )
        assert _cortex_artifacts(repo) == []

    def test_post_publication_head_change_requires_recovery(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        starting_tree = _git("rev-parse", "HEAD^{tree}", cwd=repo).stdout.strip()
        intended.write_text("cortex-v2\n")

        def _advance_after_publish(*, repo_root: Path, commit_oid: str) -> None:
            external = _git(
                "commit-tree",
                starting_tree,
                "-p",
                commit_oid,
                "-m",
                "external",
                cwd=repo_root,
            ).stdout.strip()
            ref = _git("symbolic-ref", "HEAD", cwd=repo_root).stdout.strip()
            _git("update-ref", ref, external, commit_oid, cwd=repo_root)

        monkeypatch.setattr(f"{_TX}.before_index_replace", _advance_after_publish)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 2
        assert "HEAD changed after" in msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v1\n"
        assert b"cortex-v2" in _cached_binary_diff(repo, "intended.txt")
        journal = _recovery_journal(repo)
        assert journal["phase"] == "verifying"
        assert journal["commit_oid"]

    def test_replaced_git_lock_and_index_are_not_overwritten(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        external = repo / "external.txt"
        intended.write_text("v1\n")
        external.write_text("v1\n")
        _git("add", "--", "intended.txt", "external.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("cortex-v2\n")

        def _replace_guard(*, repo_root: Path, commit_oid: str) -> None:
            del commit_oid
            active = repo_root / ".git" / "index"
            guard = repo_root / ".git" / "index.lock"
            external_index = repo_root / ".git" / "external-index"
            guard.unlink()
            guard.write_text("replacement-lock", encoding="utf-8")
            external.write_text("external-v2\n")
            env = os.environ.copy()
            env["GIT_INDEX_FILE"] = str(external_index)
            subprocess.run(
                ["git", "read-tree", "HEAD"],
                cwd=str(repo_root),
                env=env,
                check=True,
            )
            subprocess.run(
                ["git", "add", "--", "external.txt"],
                cwd=str(repo_root),
                env=env,
                check=True,
            )
            os.replace(external_index, active)

        monkeypatch.setattr(f"{_TX}.before_index_replace", _replace_guard)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 2
        assert "lock changed" in msg
        assert b"external-v2" in _cached_binary_diff(repo, "external.txt")
        guard = repo / ".git" / "index.lock"
        assert guard.read_text(encoding="utf-8") == "replacement-lock"
        journal = _recovery_journal(repo)
        assert journal["phase"] == "head_advanced"
        assert Path(journal["reconcile_index"]).is_file()

    @pytest.mark.skipif(os.name == "nt", reason="POSIX termination signal test")
    def test_sigterm_before_publication_rolls_back_cleanly(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")
        starting_head = _head_sha(repo)
        starting_index = _index_bytes(repo)

        def _terminate(*, repo_root: Path, active_index: Path) -> None:
            del repo_root, active_index
            os.kill(os.getpid(), signal.SIGTERM)

        monkeypatch.setattr(f"{_TX}.before_full_file_commit", _terminate)
        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "interrupted by signal" in msg
        assert _head_sha(repo) == starting_head
        assert _index_bytes(repo) == starting_index
        assert _cortex_artifacts(repo) == []

    def test_tampered_reconciliation_index_never_replaces_active_index(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("v1\n", encoding="utf-8")
        unrelated.write_text("base\n", encoding="utf-8")
        _git("add", "--", "intended.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n", encoding="utf-8")
        unrelated.write_text("staged\n", encoding="utf-8")
        _git("add", "--", "unrelated.txt", cwd=repo)
        active_before = _index_bytes(repo)

        def tamper(*, repo_root: Path, commit_oid: str) -> None:
            journal = _recovery_journal(repo_root)
            reconcile = Path(journal["reconcile_index"])
            tampered = reconcile.with_name(reconcile.name + ".tampered")
            tampered.write_bytes(reconcile.read_bytes())
            env = os.environ.copy()
            env["GIT_INDEX_FILE"] = str(tampered)
            _git(
                "reset",
                "-q",
                commit_oid,
                "--",
                "unrelated.txt",
                cwd=repo_root,
                env=env,
            )
            reconcile.write_bytes(tampered.read_bytes())
            tampered.unlink()

        monkeypatch.setattr(f"{_TX}.before_index_replace", tamper)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 2
        assert "reconciliation index changed" in msg
        assert _index_bytes(repo) == active_before
        journal = _recovery_journal(repo)
        assert journal["phase"] == "head_advanced"

    def test_exact_ref_compare_and_swap_preserves_external_commit(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n", encoding="utf-8")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n", encoding="utf-8")
        active_before = _index_bytes(repo)
        external_commit = ""

        def advance_ref(*, repo_root: Path, target_ref: str, expected_oid: str) -> None:
            nonlocal external_commit
            tree = _git(
                "rev-parse", f"{expected_oid}^{{tree}}", cwd=repo_root
            ).stdout.strip()
            external_commit = _git(
                "commit-tree",
                tree,
                "-p",
                expected_oid,
                "-m",
                "external",
                cwd=repo_root,
            ).stdout.strip()
            _git(
                "update-ref",
                target_ref,
                external_commit,
                expected_oid,
                cwd=repo_root,
            )

        monkeypatch.setattr(f"{_TX}.before_ref_update", advance_ref)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "HEAD changed before publication" in msg
        assert _head_sha(repo) == external_commit
        assert _index_bytes(repo) == active_before
        assert _cortex_artifacts(repo) == []

    def test_failed_hook_active_index_escape_requires_recovery(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("v1\n", encoding="utf-8")
        unrelated.write_text("base\n", encoding="utf-8")
        _git("add", "--", "intended.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n", encoding="utf-8")
        _write_hook(
            repo,
            "pre-commit",
            "#!/bin/sh\n"
            "unset GIT_INDEX_FILE\n"
            "printf 'hook-staged\\n' > unrelated.txt\n"
            "git add -- unrelated.txt\n"
            "exit 1\n",
        )

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 2
        assert "hook failed and changed external state" in msg
        staged_before_recovery = _cached_binary_diff(repo, "unrelated.txt")
        assert b"hook-staged" in staged_before_recovery
        assert _recovery_journal(repo)["phase"] == "preparing"

        recovery_code, recovery_message = recover_transaction(repo, confirm=True)

        assert recovery_code == 0, recovery_message
        assert _cached_binary_diff(repo, "unrelated.txt") == staged_before_recovery
        assert _cortex_artifacts(repo) == []

    @pytest.mark.skipif(os.name == "nt", reason="POSIX termination signal test")
    def test_sigterm_after_publication_preserves_recoverable_state(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")

        def _terminate(*, repo_root: Path, commit_oid: str) -> None:
            del repo_root, commit_oid
            os.kill(os.getpid(), signal.SIGTERM)

        monkeypatch.setattr(f"{_TX}.before_index_replace", _terminate)
        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 2
        assert "published before" in msg
        journal = _recovery_journal(repo)
        assert journal["phase"] == "head_advanced"
        monkeypatch.undo()

        recovery_code, recovery_message = recover_transaction(repo, confirm=True)
        assert recovery_code == 0, recovery_message
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        assert _cortex_artifacts(repo) == []

    @pytest.mark.skipif(os.name == "nt", reason="POSIX termination signal test")
    def test_sigterm_immediately_after_ref_cas_preserves_recovery(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n", encoding="utf-8")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n", encoding="utf-8")

        def terminate(*, repo_root: Path, commit_oid: str) -> None:
            del repo_root, commit_oid
            os.kill(os.getpid(), signal.SIGTERM)

        monkeypatch.setattr(f"{_TX}.after_ref_update", terminate)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 2
        assert "published before" in msg
        journal = _recovery_journal(repo)
        assert journal["phase"] == "reconciling"
        assert Path(journal["reconcile_index"]).is_file()
        monkeypatch.undo()

        recovery_code, recovery_message = recover_transaction(repo, confirm=True)

        assert recovery_code == 0, recovery_message
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        assert _cortex_artifacts(repo) == []

    @pytest.mark.skipif(os.name == "nt", reason="POSIX termination signal test")
    def test_sigterm_after_git_lock_link_cleans_proven_lock(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n", encoding="utf-8")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n", encoding="utf-8")
        starting_head = _head_sha(repo)
        starting_index = _index_bytes(repo)

        def terminate(*, git_lock: Path, source_index: Path) -> None:
            del git_lock, source_index
            os.kill(os.getpid(), signal.SIGTERM)

        monkeypatch.setattr(f"{_TX}.after_git_lock_link", terminate)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)

        assert code == 1
        assert "interrupted by signal" in msg
        assert _head_sha(repo) == starting_head
        assert _index_bytes(repo) == starting_index
        assert _cortex_artifacts(repo) == []

    def test_linked_worktrees_use_independent_indexes_and_locks(
        self, tmp_path: Path
    ) -> None:
        repo_dir = tmp_path / "main"
        repo_dir.mkdir()
        repo = _init_repo(repo_dir)
        intended = repo / "intended.txt"
        intended.write_text("main-v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        linked = tmp_path / "linked"
        _git("worktree", "add", "-q", "-b", "linked", str(linked), cwd=repo)

        main_index, main_err = resolve_active_index(repo)
        linked_index, linked_err = resolve_active_index(linked)
        assert main_err is None and linked_err is None
        assert main_index is not None and linked_index is not None
        assert main_index != linked_index

        intended.write_text("main-v2\n")
        linked_intended = linked / "intended.txt"
        linked_intended.write_text("linked-v2\n")
        main_code, main_msg = git_commit("fix: main", ["intended.txt"], cwd=repo)
        linked_code, linked_msg = git_commit(
            "fix: linked", ["intended.txt"], cwd=linked
        )

        assert main_code == 0, main_msg
        assert linked_code == 0, linked_msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "main-v2\n"
        assert _git("show", "HEAD:intended.txt", cwd=linked).stdout == "linked-v2\n"
        assert not cortex_lock_path(main_index).exists()
        assert not cortex_lock_path(linked_index).exists()

    @pytest.mark.skipif(os.name == "nt", reason="POSIX process-group crash test")
    @pytest.mark.parametrize(
        ("hook_name", "expected_phase", "expected_head_changed"),
        [
            ("pre-commit", "preparing", False),
            ("post-commit", "verifying", True),
        ],
    )
    def test_sigkill_leaves_deterministic_recovery_state(
        self,
        tmp_path: Path,
        hook_name: str,
        expected_phase: str,
        expected_head_changed: bool,
    ) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")
        starting_head = _head_sha(repo)
        marker = repo / "hook-paused"
        _write_hook(
            repo,
            hook_name,
            "#!/bin/sh\n"
            f"ps -o pgid= -p $$ | tr -d ' ' > {marker}.tmp\n"
            f"mv {marker}.tmp {marker}\n"
            "sleep 30\n",
        )
        project_root = Path(__file__).resolve().parents[2]
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root)
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "claude_ctx_py.git.standalone_cli",
                "commit",
                "fix: intended",
                "intended.txt",
            ],
            cwd=repo,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        for _attempt in range(200):
            if marker.exists():
                break
            if process.poll() is not None:
                stdout, stderr = process.communicate()
                pytest.fail(f"transaction exited before pause: {stdout} {stderr}")
            time.sleep(0.025)
        else:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            pytest.fail("transaction hook did not reach its pause marker")

        second_code, second_message = git_commit(
            "fix: competing", ["intended.txt"], cwd=repo
        )
        assert second_code == 1
        assert "already held" in second_message

        hook_process_group = int(marker.read_text(encoding="utf-8").strip())
        os.killpg(process.pid, signal.SIGKILL)
        try:
            os.killpg(hook_process_group, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=5)
        journal = _recovery_journal(repo)
        assert journal["phase"] == expected_phase
        assert (_head_sha(repo) != starting_head) is expected_head_changed
        assert Path(journal["prepared_index"]).is_file()

        recovery_code, recovery_message = recover_transaction(repo, confirm=True)

        assert recovery_code == 0, recovery_message
        if expected_head_changed:
            assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        else:
            assert _head_sha(repo) == starting_head
        assert _cortex_artifacts(repo) == []

    @pytest.mark.skipif(os.name == "nt", reason="POSIX fork and SIGKILL test")
    def test_sigkill_while_holding_git_lock_is_recoverable(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("v1\n", encoding="utf-8")
        unrelated.write_text("base\n", encoding="utf-8")
        _git("add", "--", "intended.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n", encoding="utf-8")
        unrelated.write_text("staged\n", encoding="utf-8")
        _git("add", "--", "unrelated.txt", cwd=repo)
        unrelated_before = _cached_binary_diff(repo, "unrelated.txt")
        paused = repo / ".git" / "cortex-lock-paused"

        def pause_with_lock(*, repo_root: Path, commit_oid: str) -> None:
            del repo_root, commit_oid
            paused.touch()
            time.sleep(30)

        monkeypatch.setattr(f"{_TX}.before_index_replace", pause_with_lock)
        context = multiprocessing.get_context("fork")
        process = context.Process(
            target=git_commit,
            args=("fix: intended", ["intended.txt"]),
            kwargs={"cwd": repo},
        )
        process.start()
        for _attempt in range(200):
            if paused.exists():
                break
            if not process.is_alive():
                pytest.fail("transaction exited before the Git lock pause")
            time.sleep(0.025)
        else:
            process.kill()
            process.join()
            pytest.fail("transaction did not reach the Git lock pause")

        process.kill()
        process.join(timeout=5)
        assert process.exitcode is not None
        assert (repo / ".git" / "index.lock").exists()

        recovery_code, recovery_message = recover_transaction(repo, confirm=True)

        assert recovery_code == 0, recovery_message
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        assert _cached_binary_diff(repo, "unrelated.txt") == unrelated_before
        assert _cortex_artifacts(repo) == []

    @pytest.mark.skipif(os.name == "nt", reason="POSIX process-group signal test")
    def test_sigterm_stops_hook_process_group_before_rollback(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        intended.write_text("v1\n", encoding="utf-8")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n", encoding="utf-8")
        starting_head = _head_sha(repo)
        starting_index = _index_bytes(repo)
        started = repo / ".git" / "hook-started"
        late_effect = repo / "late-hook-effect.txt"
        _write_hook(
            repo,
            "pre-commit",
            "#!/bin/sh\n" f"touch {started}\n" "sleep 2\n" f"touch {late_effect}\n",
        )
        project_root = Path(__file__).resolve().parents[2]
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root)
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "claude_ctx_py.git.standalone_cli",
                "commit",
                "fix: intended",
                "intended.txt",
            ],
            cwd=repo,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _attempt in range(200):
            if started.exists():
                break
            if process.poll() is not None:
                stdout, stderr = process.communicate()
                pytest.fail(f"transaction exited before hook pause: {stdout} {stderr}")
            time.sleep(0.025)
        else:
            process.kill()
            process.wait()
            pytest.fail("transaction hook did not start")

        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=5)
        time.sleep(2.2)

        assert process.returncode == 1
        assert not late_effect.exists()
        assert _head_sha(repo) == starting_head
        assert _index_bytes(repo) == starting_index
        assert _cortex_artifacts(repo) == []

    def test_transaction_exception_rolls_back_and_releases_lock(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")

        def _boom(*, repo_root: Path, active_index: Path) -> None:
            del repo_root, active_index
            raise RuntimeError("boom")

        monkeypatch.setattr(f"{_TX}.before_full_file_commit", _boom)

        head_before = _head_sha(repo)
        index_before = _index_bytes(repo)

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 1
        assert "Commit failed" in msg
        assert "boom" in msg
        assert _head_sha(repo) == head_before
        assert _index_bytes(repo) == index_before
        assert intended.read_text() == "v2\n"
        assert _cortex_artifacts(repo) == []

        monkeypatch.undo()
        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 0, msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        assert _cortex_artifacts(repo) == []

    def test_unrelated_index_only_staging_unchanged(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        unrelated = repo / "unrelated.txt"
        intended.write_text("intended-v1\n")
        unrelated.write_text("unrelated-v1\n")
        _git("add", "--", "intended.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        intended.write_text("intended-v2\n")
        unrelated.write_text("unrelated-staged\n")
        _git("add", "--", "unrelated.txt", cwd=repo)
        unrelated.write_text("unrelated-worktree\n")
        before = _cached_binary_diff(repo, "unrelated.txt")
        assert before

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 0, msg
        assert _cached_binary_diff(repo, "unrelated.txt") == before
        assert unrelated.read_text() == "unrelated-worktree\n"
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "intended-v2\n"
        assert _git("show", "HEAD:unrelated.txt", cwd=repo).stdout == "unrelated-v1\n"

    def test_stale_cortex_lock_fails_closed_without_force(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")

        active, err = resolve_active_index(repo)
        assert err is None
        assert active is not None
        stale, stale_err = acquire_cortex_lock(repo_root=repo, active_index=active)
        assert stale_err is None
        assert stale is not None

        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 1
        assert "already held" in msg
        assert stale.exists()
        assert _head_sha(repo) == _git("rev-parse", "HEAD", cwd=repo).stdout.strip()
        stale.unlink()

    def test_force_lock_recovers_valid_stale_cortex_lock(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        intended.write_text("v2\n")

        active, err = resolve_active_index(repo)
        assert err is None
        assert active is not None
        stale = cortex_lock_path(active)
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        stale.write_text(
            json.dumps(
                {
                    "schema_version": CORTEX_LOCK_SCHEMA_VERSION,
                    "pid": dead.pid,
                    "hostname": current_hostname(),
                    "created_at": "2026-01-01T00:00:00+00:00",
                    "repository_root": str(repo),
                    "active_index": str(active),
                }
            )
            + "\n",
            encoding="utf-8",
        )
        assert stale.exists()

        code, msg = git_commit(
            "fix: intended",
            ["intended.txt"],
            force_lock=True,
            cwd=repo,
        )
        assert code == 0, msg
        assert _git("show", "HEAD:intended.txt", cwd=repo).stdout == "v2\n"
        assert not cortex_lock_path(active).exists()
        assert _cortex_artifacts(repo) == []

    def test_successful_and_failed_paths_leave_no_cortex_files(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path, enable_hooks=True)
        intended = repo / "intended.txt"
        intended.write_text("v1\n")
        _git("add", "--", "intended.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)

        intended.write_text("v2\n")
        code, msg = git_commit("fix: intended", ["intended.txt"], cwd=repo)
        assert code == 0, msg
        assert _cortex_artifacts(repo) == []

        intended.write_text("v3\n")
        _write_hook(repo, "pre-commit", "#!/bin/sh\nexit 1\n")
        code, msg = git_commit("fix: again", ["intended.txt"], cwd=repo)
        assert code == 1, msg
        assert _cortex_artifacts(repo) == []

    def test_no_staged_changes_real_git(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        tracked = repo / "same.txt"
        tracked.write_text("unchanged\n")
        _git("add", "--", "same.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        index_before = _index_bytes(repo)
        head_before = _head_sha(repo)

        code, msg = git_commit("fix: nothing", ["same.txt"], cwd=repo)
        assert code == 1
        assert "no staged" in msg.lower()
        assert _index_bytes(repo) == index_before
        assert _head_sha(repo) == head_before
        assert _cortex_artifacts(repo) == []
