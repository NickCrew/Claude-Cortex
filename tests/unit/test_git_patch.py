"""Unit and real-Git tests for transactional patch commits."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from claude_ctx_py.git.patch import git_patch
from claude_ctx_py.git.transaction import TransactionOutcome, TransactionResult

_PATCH_MOD = "claude_ctx_py.git.patch"


def _git(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        check=check,
        capture_output=True,
        text=True,
    )


def _write_lf(path: Path, text: str) -> None:
    """Write *text* with LF endings on every platform."""
    path.write_bytes(text.encode("utf-8"))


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
        disabled = path / ".git" / "no-hooks"
        disabled.mkdir(parents=True, exist_ok=True)
        _git("config", "core.hooksPath", str(disabled), cwd=path)
    return path


def _write_hook(repo: Path, name: str, body: str) -> None:
    hook = repo / ".git" / "hooks" / name
    _write_lf(hook, body)
    hook.chmod(hook.stat().st_mode | stat.S_IEXEC)


def _cached_diff(repo: Path) -> bytes:
    return subprocess.run(
        ["git", "diff", "--cached", "--binary"],
        cwd=str(repo),
        check=True,
        capture_output=True,
    ).stdout


def _head(repo: Path) -> str:
    result = _git("rev-parse", "--verify", "HEAD", cwd=repo, check=False)
    return result.stdout.strip() if result.returncode == 0 else ""


def _artifacts(repo: Path) -> list[Path]:
    artifacts = sorted((repo / ".git").glob("*cortex*"))
    index_lock = repo / ".git" / "index.lock"
    if index_lock.exists():
        artifacts.append(index_lock)
    return artifacts


def _top_hunk() -> str:
    return (
        "diff --git a/f.txt b/f.txt\n"
        "--- a/f.txt\n"
        "+++ b/f.txt\n"
        "@@ -1,3 +1,3 @@\n"
        "-line1\n"
        "+LINE1-changed\n"
        " line2\n"
        " line3\n"
    )


@pytest.mark.unit
class TestGitPatch:
    @patch(f"{_PATCH_MOD}.commit_patch")
    @patch(f"{_PATCH_MOD}.resolve_repo_root")
    def test_success(self, mock_root, mock_commit, tmp_path: Path) -> None:
        target = tmp_path / "file.py"
        _write_lf(target, "x")
        mock_root.return_value = (tmp_path, None)
        captured: dict[str, str] = {}

        def _commit(*args, **kwargs):
            del kwargs
            captured["diff"] = args[2].read_text()
            return TransactionResult(
                outcome=TransactionOutcome.COMMITTED,
                exit_code=0,
                message='Committed "fix: bug" with 1 file(s)',
            )

        mock_commit.side_effect = _commit

        code, msg = git_patch("fix: bug", ["file.py"], "diff content", cwd=tmp_path)

        assert code == 0
        assert "Committed" in msg
        assert captured["diff"] == "diff content\n"

    @patch(f"{_PATCH_MOD}.resolve_repo_root")
    def test_empty_diff(self, mock_root, tmp_path: Path) -> None:
        target = tmp_path / "file.py"
        _write_lf(target, "x")
        mock_root.return_value = (tmp_path, None)
        code, msg = git_patch("fix: bug", ["file.py"], "", cwd=tmp_path)
        assert code == 1
        assert "empty" in msg.lower()

    @patch(f"{_PATCH_MOD}.commit_patch")
    @patch(f"{_PATCH_MOD}.resolve_repo_root")
    def test_recovery_required_is_forwarded(
        self, mock_root, mock_commit, tmp_path: Path
    ) -> None:
        target = tmp_path / "file.py"
        _write_lf(target, "x")
        mock_root.return_value = (tmp_path, None)
        mock_commit.return_value = TransactionResult(
            outcome=TransactionOutcome.RECOVERY_REQUIRED,
            exit_code=2,
            message="Recovery index: /repo/.git/index.cortex-recovery",
        )
        code, msg = git_patch("fix: bug", ["file.py"], "diff", cwd=tmp_path)
        assert code == 2
        assert "Recovery index" in msg

    @patch(
        f"{_PATCH_MOD}.resolve_repo_root",
        return_value=(None, "Not a git repository"),
    )
    def test_not_in_repo(self, _mock_root) -> None:
        code, _msg = git_patch("fix: bug", ["f.py"], "diff")
        assert code == 1


@pytest.mark.integration
class TestGitPatchIntegration:
    def _base_repo(self, tmp_path: Path, *, hooks: bool = False) -> Path:
        repo = _init_repo(tmp_path, enable_hooks=hooks)
        _write_lf(repo / "f.txt", "line1\nline2\nline3\nline4\nline5\n")
        _write_lf(repo / "unrelated.txt", "base\n")
        _git("add", "--", "f.txt", "unrelated.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        return repo

    def test_partial_diff_commits_only_named_hunks(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path)
        target = repo / "f.txt"
        _write_lf(target, "LINE1-changed\nline2\nline3\nline4\nLINE5-changed\n")

        code, msg = git_patch("fix: line1", ["f.txt"], _top_hunk(), cwd=repo)

        assert code == 0, msg
        committed = _git("show", "HEAD:f.txt", cwd=repo).stdout
        assert committed == "LINE1-changed\nline2\nline3\nline4\nline5\n"
        assert "+LINE5-changed" in _git("diff", "--", "f.txt", cwd=repo).stdout
        assert _artifacts(repo) == []

    def test_preserves_unrelated_staging_exactly(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path)
        _write_lf(repo / "f.txt", "LINE1-changed\nline2\nline3\nline4\nLINE5-changed\n")
        unrelated = repo / "unrelated.txt"
        _write_lf(unrelated, "staged\n")
        _git("add", "--", "unrelated.txt", cwd=repo)
        _write_lf(unrelated, "worktree\n")
        before = _cached_diff(repo)

        code, msg = git_patch("fix: line1", ["f.txt"], _top_hunk(), cwd=repo)

        assert code == 0, msg
        assert _cached_diff(repo) == before
        assert unrelated.read_text() == "worktree\n"
        assert _artifacts(repo) == []

    def test_rejects_staged_overlap_without_mutation(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path)
        target = repo / "f.txt"
        _write_lf(target, "LINE1-changed\nline2\nline3\nline4\nline5\n")
        _git("add", "--", "f.txt", cwd=repo)
        head_before = _head(repo)
        staged_before = _cached_diff(repo)

        code, msg = git_patch("fix: line1", ["f.txt"], _top_hunk(), cwd=repo)

        assert code == 1
        assert "already contain staged changes" in msg
        assert _head(repo) == head_before
        assert _cached_diff(repo) == staged_before
        assert _artifacts(repo) == []

    def test_apply_failure_rolls_back(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path)
        head_before = _head(repo)
        staged_before = _cached_diff(repo)

        code, msg = git_patch("fix: bad", ["f.txt"], "not a patch", cwd=repo)

        assert code == 1
        assert "Failed to apply" in msg
        assert _head(repo) == head_before
        assert _cached_diff(repo) == staged_before
        assert _artifacts(repo) == []

    def test_failed_hook_rolls_back(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path, hooks=True)
        _write_lf(repo / "f.txt", "LINE1-changed\nline2\nline3\nline4\nLINE5-changed\n")
        head_before = _head(repo)
        staged_before = _cached_diff(repo)
        _write_hook(repo, "pre-commit", "#!/bin/sh\necho hook failed >&2\nexit 1\n")

        code, msg = git_patch("fix: line1", ["f.txt"], _top_hunk(), cwd=repo)

        assert code == 1
        assert "hook failed" in msg
        assert _head(repo) == head_before
        assert _cached_diff(repo) == staged_before
        assert _artifacts(repo) == []

    def test_hook_cannot_add_unexpected_path(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path, hooks=True)
        _write_lf(repo / "f.txt", "LINE1-changed\nline2\nline3\nline4\nLINE5-changed\n")
        _write_lf(repo / "unrelated.txt", "hook change\n")
        head_before = _head(repo)
        staged_before = _cached_diff(repo)
        _write_hook(repo, "pre-commit", "#!/bin/sh\ngit add -- unrelated.txt\n")

        code, msg = git_patch("fix: line1", ["f.txt"], _top_hunk(), cwd=repo)

        assert code == 1
        assert "pre-commit hook changed" in msg
        assert _head(repo) == head_before
        assert _cached_diff(repo) == staged_before
        assert _artifacts(repo) == []

    def test_deleted_path_patch(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path)
        target = repo / "f.txt"
        target.unlink()
        diff = _git("diff", "--binary", "--", "f.txt", cwd=repo).stdout

        code, msg = git_patch("fix: delete", ["f.txt"], diff, cwd=repo)

        assert code == 0, msg
        missing = _git("cat-file", "-e", "HEAD:f.txt", cwd=repo, check=False)
        assert missing.returncode != 0
        assert _artifacts(repo) == []

    def test_binary_patch(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path)
        binary = repo / "blob.bin"
        binary.write_bytes(b"\x00base\xff")
        _git("add", "--", "blob.bin", cwd=repo)
        _git("commit", "-qm", "add binary", cwd=repo)
        binary.write_bytes(b"\x00changed\xfe")
        diff = _git("diff", "--binary", "--", "blob.bin", cwd=repo).stdout

        code, msg = git_patch("fix: binary", ["blob.bin"], diff, cwd=repo)

        assert code == 0, msg
        committed = subprocess.run(
            ["git", "show", "HEAD:blob.bin"],
            cwd=repo,
            check=True,
            capture_output=True,
        ).stdout
        assert committed == b"\x00changed\xfe"
        assert _artifacts(repo) == []

    def test_rename_patch(self, tmp_path: Path) -> None:
        repo = self._base_repo(tmp_path)
        source = repo / "f.txt"
        destination = repo / "renamed.txt"
        source.rename(destination)
        deletion = _git("diff", "--binary", "--", "f.txt", cwd=repo).stdout
        addition = _git(
            "diff",
            "--binary",
            "--no-index",
            "--",
            "/dev/null",
            "renamed.txt",
            cwd=repo,
            check=False,
        ).stdout
        diff = deletion + addition

        code, msg = git_patch(
            "refactor: rename", ["f.txt", "renamed.txt"], diff, cwd=repo
        )

        assert code == 0, msg
        changed = _git(
            "diff-tree", "--no-commit-id", "--name-only", "-r", "HEAD", cwd=repo
        ).stdout.splitlines()
        assert set(changed) == {"f.txt", "renamed.txt"}
        assert _artifacts(repo) == []
