"""Unit tests for claude_ctx_py.git.transaction helpers."""

from __future__ import annotations

import errno
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Optional

import pytest

from claude_ctx_py.git.transaction import (
    CORTEX_LOCK_SCHEMA_VERSION,
    MISSING_INDEX_FINGERPRINT,
    OwnerLiveness,
    acquire_cortex_lock,
    canonicalize_repo_path,
    check_pid_liveness,
    cleanup_temp_index,
    cortex_lock_path,
    create_temp_index,
    current_hostname,
    fingerprint_index,
    initialize_temp_index,
    isolated_git_env,
    literal_pathspec,
    release_cortex_lock,
    resolve_active_index,
    validate_replaceable_cortex_lock,
)
from claude_ctx_py.git.run import run_git

_TX = "claude_ctx_py.git.transaction"


def _git(*args: str, cwd: Path) -> None:
    code, _out, err = run_git(list(args), cwd)
    assert code == 0, err


def _init_repo(path: Path) -> Path:
    _git("init", "-q", cwd=path)
    _git("config", "user.email", "test@example.com", cwd=path)
    _git("config", "user.name", "Test User", cwd=path)
    _git("config", "commit.gpgsign", "false", cwd=path)
    return path


@pytest.mark.unit
class TestLiteralPathspec:
    def test_wraps_repo_relative_path(self) -> None:
        assert literal_pathspec("src/foo[bar].txt") == ":(literal)src/foo[bar].txt"

    def test_preserves_nested_path(self) -> None:
        assert literal_pathspec("a/b/c") == ":(literal)a/b/c"


@pytest.mark.unit
class TestIsolatedGitEnv:
    def test_sets_git_index_file(self, tmp_path: Path) -> None:
        index = tmp_path / "alt-index"
        env = isolated_git_env(index)
        assert env == {"GIT_INDEX_FILE": str(index)}


@pytest.mark.unit
class TestFingerprintIndex:
    def test_missing_index_uses_sentinel(self, tmp_path: Path) -> None:
        assert fingerprint_index(tmp_path / "index") == MISSING_INDEX_FINGERPRINT

    def test_directory_is_treated_as_missing(self, tmp_path: Path) -> None:
        target = tmp_path / "index"
        target.mkdir()
        assert fingerprint_index(target) == MISSING_INDEX_FINGERPRINT

    def test_digest_changes_with_content(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"alpha")
        first = fingerprint_index(index)
        index.write_bytes(b"beta")
        second = fingerprint_index(index)
        assert first != second
        assert first != MISSING_INDEX_FINGERPRINT

    def test_digest_is_stable_for_same_bytes(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"same")
        assert fingerprint_index(index) == fingerprint_index(index)


@pytest.mark.unit
class TestCortexLock:
    def test_lock_path_sits_beside_index(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        assert cortex_lock_path(index) == tmp_path / "index.cortex.lock"

    def test_acquire_writes_owner_metadata(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock, err = acquire_cortex_lock(repo_root=tmp_path, active_index=index)
        assert err is None
        assert lock is not None
        assert lock.exists()
        payload = json.loads(lock.read_text(encoding="utf-8"))
        assert payload["schema_version"] == CORTEX_LOCK_SCHEMA_VERSION
        assert payload["pid"] == os.getpid()
        assert payload["hostname"] == current_hostname()
        assert payload["created_at"]
        assert payload["repository_root"] == str(tmp_path)
        assert payload["active_index"] == str(index)
        release_cortex_lock(lock)
        assert not lock.exists()

    def test_acquire_is_exclusive(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        first, err = acquire_cortex_lock(repo_root=tmp_path, active_index=index)
        assert err is None
        assert first is not None
        second, err2 = acquire_cortex_lock(repo_root=tmp_path, active_index=index)
        assert second is None
        assert err2 is not None
        assert "already held" in err2
        release_cortex_lock(first)

    def test_release_never_deletes_git_index_lock(self, tmp_path: Path) -> None:
        git_lock = tmp_path / "index.lock"
        git_lock.write_text("owned-by-git")
        release_cortex_lock(git_lock)
        assert git_lock.exists()
        assert git_lock.read_text() == "owned-by-git"

    def test_release_refuses_replaced_cortex_lock(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock, err = acquire_cortex_lock(repo_root=tmp_path, active_index=index)
        assert err is None
        assert lock is not None

        lock.unlink()
        lock.write_text("replacement", encoding="utf-8")
        release_cortex_lock(lock)

        assert lock.read_text(encoding="utf-8") == "replacement"


def _dead_pid() -> int:
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def _write_lock_payload(
    lock_path: Path,
    *,
    repo_root: Path,
    active_index: Path,
    schema_version: int = CORTEX_LOCK_SCHEMA_VERSION,
    pid: Optional[int] = None,
    hostname: Optional[str] = None,
    created_at: str = "2026-01-01T00:00:00+00:00",
    extra: Optional[str] = None,
) -> None:
    if extra is not None:
        lock_path.write_text(extra, encoding="utf-8")
        return
    payload = {
        "schema_version": schema_version,
        "pid": _dead_pid() if pid is None else pid,
        "hostname": current_hostname() if hostname is None else hostname,
        "created_at": created_at,
        "repository_root": str(repo_root),
        "active_index": str(active_index),
    }
    lock_path.write_text(json.dumps(payload) + "\n", encoding="utf-8")


@pytest.mark.unit
class TestPidLiveness:
    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX os.kill probe")
    def test_permission_denied_is_alive(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def _denied(pid: int, sig: int) -> None:
            raise PermissionError()

        monkeypatch.setattr(os, "kill", _denied)
        assert check_pid_liveness(12345) is OwnerLiveness.ALIVE

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX os.kill probe")
    def test_process_not_found_is_dead(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def _missing(pid: int, sig: int) -> None:
            raise ProcessLookupError()

        monkeypatch.setattr(os, "kill", _missing)
        assert check_pid_liveness(12345) is OwnerLiveness.DEAD

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX os.kill probe")
    def test_unexpected_oserror_is_unknown(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _boom(pid: int, sig: int) -> None:
            raise OSError(errno.EIO if hasattr(errno, "EIO") else 5, "io")

        monkeypatch.setattr(os, "kill", _boom)
        assert check_pid_liveness(12345) is OwnerLiveness.UNKNOWN

    def test_current_process_is_alive(self) -> None:
        assert check_pid_liveness(os.getpid()) is OwnerLiveness.ALIVE


@pytest.mark.unit
class TestCortexLockRecovery:
    def test_force_replaces_dead_owner_lock(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        dead = _dead_pid()
        _write_lock_payload(lock_path, repo_root=tmp_path, active_index=index, pid=dead)
        original = lock_path.read_text(encoding="utf-8")

        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert err is None
        assert acquired == lock_path
        assert lock_path.exists()
        assert lock_path.read_text(encoding="utf-8") != original
        payload = json.loads(lock_path.read_text(encoding="utf-8"))
        assert payload["pid"] == os.getpid()
        assert payload["hostname"] == current_hostname()
        assert payload["schema_version"] == CORTEX_LOCK_SCHEMA_VERSION
        release_cortex_lock(lock_path)

    def test_force_refuses_live_owner(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        live_pid = os.getpid()
        _write_lock_payload(
            lock_path, repo_root=tmp_path, active_index=index, pid=live_pid
        )
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "live process" in err
        assert str(live_pid) in err
        assert str(lock_path) in err
        assert lock_path.exists()

    def test_force_refuses_foreign_host(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        dead = _dead_pid()
        _write_lock_payload(
            lock_path,
            repo_root=tmp_path,
            active_index=index,
            pid=dead,
            hostname="other-host.example",
        )
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "another host" in err
        assert str(dead) in err
        assert str(lock_path) in err
        assert "other-host.example" not in err
        assert lock_path.exists()

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX os.kill probe")
    def test_force_treats_permission_denied_as_live(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _denied(pid: int, sig: int) -> None:
            raise PermissionError()

        monkeypatch.setattr(os, "kill", _denied)
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        _write_lock_payload(lock_path, repo_root=tmp_path, active_index=index, pid=4242)
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "live process" in err
        assert "4242" in err
        assert lock_path.exists()

    @pytest.mark.skipif(sys.platform == "win32", reason="POSIX os.kill probe")
    def test_force_refuses_unknown_owner_liveness(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def _unknown(pid: int, sig: int) -> None:
            raise OSError(errno.EIO if hasattr(errno, "EIO") else 5, "io")

        monkeypatch.setattr(os, "kill", _unknown)
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        _write_lock_payload(lock_path, repo_root=tmp_path, active_index=index, pid=4242)
        original = lock_path.read_bytes()

        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "Cannot confirm Cortex lock owner is dead" in err
        assert "4242" in err
        assert str(lock_path) in err
        assert lock_path.exists()
        assert lock_path.read_bytes() == original

    def test_force_refuses_symlink_lock(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        target = tmp_path / "lock-target"
        target.write_bytes(b"target-payload")
        try:
            lock_path.symlink_to("lock-target")
        except (OSError, NotImplementedError):
            pytest.skip("platform cannot create symlinks")
        link_dest = lock_path.readlink()
        target_bytes = target.read_bytes()

        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "not a regular file" in err
        assert str(lock_path) in err
        assert lock_path.is_symlink()
        assert lock_path.readlink() == link_dest
        assert target.read_bytes() == target_bytes

    def test_force_refuses_directory_lock(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        lock_path.mkdir()

        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "not a regular file" in err
        assert str(lock_path) in err
        assert lock_path.is_dir()
        assert not lock_path.is_symlink()
        assert list(lock_path.iterdir()) == []

    def test_force_rejects_malformed_metadata(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        _write_lock_payload(
            lock_path,
            repo_root=tmp_path,
            active_index=index,
            extra="{not-json",
        )
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "malformed" in err
        assert lock_path.exists()
        assert lock_path.read_text(encoding="utf-8") == "{not-json"

    def test_force_rejects_missing_schema_fields(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        lock_path.write_text('{"schema_version": 2, "pid": 1}\n', encoding="utf-8")
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "malformed" in err
        assert lock_path.exists()

    def test_force_rejects_legacy_schema(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        legacy = {
            "schema_version": 1,
            "pid": _dead_pid(),
            "created_at": "2026-01-01T00:00:00+00:00",
            "repository_root": str(tmp_path),
            "active_index": str(index),
        }
        lock_path.write_text(json.dumps(legacy) + "\n", encoding="utf-8")
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "malformed" in err
        assert lock_path.exists()

    def test_force_rejects_mismatched_repository(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        other_root = tmp_path / "other-repo"
        other_root.mkdir()
        _write_lock_payload(lock_path, repo_root=other_root, active_index=index)
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "repository" in err
        assert lock_path.exists()

    def test_force_rejects_mismatched_index(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        other_index = tmp_path / "other-index"
        index.write_bytes(b"idx")
        other_index.write_bytes(b"other")
        lock_path = cortex_lock_path(index)
        _write_lock_payload(lock_path, repo_root=tmp_path, active_index=other_index)
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "active index" in err
        assert lock_path.exists()

    def test_force_refuses_changed_lock_race(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        lock_path = cortex_lock_path(index)
        _write_lock_payload(lock_path, repo_root=tmp_path, active_index=index)

        def _swap(path: Path) -> None:
            path.write_text("swapped-during-recovery\n", encoding="utf-8")

        monkeypatch.setattr(f"{_TX}.before_replace_cortex_lock", _swap)
        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert acquired is None
        assert err is not None
        assert "changed" in err
        assert lock_path.exists()
        assert lock_path.read_text(encoding="utf-8") == "swapped-during-recovery\n"

    def test_force_never_removes_git_owned_index_lock(self, tmp_path: Path) -> None:
        index = tmp_path / "index"
        index.write_bytes(b"idx")
        git_lock = tmp_path / "index.lock"
        git_lock.write_text("owned-by-git")
        lock_path = cortex_lock_path(index)
        _write_lock_payload(lock_path, repo_root=tmp_path, active_index=index)

        acquired, err = acquire_cortex_lock(
            repo_root=tmp_path, active_index=index, force=True
        )
        assert err is None
        assert acquired is not None
        assert git_lock.exists()
        assert git_lock.read_text() == "owned-by-git"
        release_cortex_lock(acquired)

        refusal = validate_replaceable_cortex_lock(
            git_lock, repo_root=tmp_path, active_index=index
        )
        assert refusal is not None
        assert "index.lock" in refusal
        assert git_lock.exists()


@pytest.mark.unit
class TestTempIndexCleanup:
    def test_removes_temp_index_and_its_lock(self, tmp_path: Path) -> None:
        temp_index = tmp_path / "index.cortex-abc"
        temp_lock = tmp_path / "index.cortex-abc.lock"
        temp_index.write_bytes(b"tmp")
        temp_lock.write_text("lock")
        cleanup_temp_index(temp_index)
        assert not temp_index.exists()
        assert not temp_lock.exists()

    def test_missing_files_are_not_an_error(self, tmp_path: Path) -> None:
        cleanup_temp_index(tmp_path / "index.cortex-missing")

    def test_does_not_touch_git_owned_index_lock(self, tmp_path: Path) -> None:
        git_lock = tmp_path / "index.lock"
        git_lock.write_text("owned-by-git")
        # Safety guard: a mis-pointed cleanup must refuse this name.
        cleanup_temp_index(tmp_path / "index")
        assert git_lock.exists()

    def test_create_then_cleanup_leaves_no_artifacts(self, tmp_path: Path) -> None:
        active = tmp_path / "index"
        active.write_bytes(b"real")
        created, err = create_temp_index(active)
        assert err is None
        assert created is not None
        assert not created.exists()
        assert created.parent == tmp_path
        assert created.name.startswith("index.cortex-")
        leftover_lock = Path(str(created) + ".lock")
        leftover_lock.write_text("git-temp-lock")
        cleanup_temp_index(created)
        assert not created.exists()
        assert not leftover_lock.exists()
        assert active.exists()

    def test_create_temp_index_returns_absent_path(self, tmp_path: Path) -> None:
        active = tmp_path / "index"
        active.write_bytes(b"real")
        created, err = create_temp_index(active)
        assert err is None
        assert created is not None
        assert not created.exists()
        assert not created.is_file()


@pytest.mark.unit
class TestCanonicalizeRepoPath:
    def test_relative_path_from_subdirectory(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        sub = repo / "pkg"
        sub.mkdir(parents=True)
        (sub / "mod.py").write_text("x")
        path, err = canonicalize_repo_path("mod.py", cwd=sub, repo_root=repo)
        assert err is None
        assert path == "pkg/mod.py"

    def test_absolute_path(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        target = repo / "a" / "b.txt"
        target.parent.mkdir(parents=True)
        target.write_text("x")
        path, err = canonicalize_repo_path(str(target), cwd=repo, repo_root=repo)
        assert err is None
        assert path == "a/b.txt"

    def test_symlink_keeps_link_path(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        target = repo / "target.txt"
        target.write_text("target")
        link = repo / "the-link"
        try:
            link.symlink_to("target.txt")
        except (OSError, NotImplementedError):
            pytest.skip("platform cannot create symlinks")
        path, err = canonicalize_repo_path("the-link", cwd=repo, repo_root=repo)
        assert err is None
        assert path == "the-link"

    def test_rejects_path_outside_repo(self, tmp_path: Path) -> None:
        repo = tmp_path / "repo"
        repo.mkdir()
        outside = tmp_path / "other.txt"
        outside.write_text("x")
        path, err = canonicalize_repo_path(str(outside), cwd=repo, repo_root=repo)
        assert path is None
        assert err is not None
        assert "outside" in err


@pytest.mark.unit
class TestResolveActiveIndex:
    def test_returns_absolute_index_path(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        index, err = resolve_active_index(repo)
        assert err is None
        assert index is not None
        assert index.is_absolute()
        assert index.name == "index"
        assert index.parent == (repo / ".git").resolve()

    def test_reports_git_failure(self, tmp_path: Path) -> None:
        index, err = resolve_active_index(tmp_path)
        assert index is None
        assert err is not None
        assert "Failed to resolve git index" in err


@pytest.mark.unit
class TestInitializeTempIndex:
    def test_unborn_repo_uses_empty_tree(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        active = (repo / ".git" / "index").resolve()
        created, err = create_temp_index(active)
        assert err is None
        assert created is not None
        assert not created.exists()
        try:
            init_err = initialize_temp_index(repo, isolated_git_env(created))
            assert init_err is None
            assert created.is_file()
            code, out, _err = run_git(
                ["ls-files"],
                repo,
                env=isolated_git_env(created),
            )
            assert code == 0
            assert out.strip() == ""
        finally:
            cleanup_temp_index(created)

    def test_copies_head_tree(self, tmp_path: Path) -> None:
        repo = _init_repo(tmp_path)
        tracked = repo / "tracked.txt"
        tracked.write_text("hello")
        _git("add", "--", "tracked.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        active = (repo / ".git" / "index").resolve()
        created, err = create_temp_index(active)
        assert err is None
        assert created is not None
        assert not created.exists()
        try:
            init_err = initialize_temp_index(repo, isolated_git_env(created))
            assert init_err is None
            code, out, _err = run_git(
                ["ls-files"],
                repo,
                env=isolated_git_env(created),
            )
            assert code == 0
            assert out.strip() == "tracked.txt"
        finally:
            cleanup_temp_index(created)

    def test_initialize_uses_absent_path_from_create_temp_index(
        self, tmp_path: Path
    ) -> None:
        """``create_temp_index`` must hand ``read-tree`` a missing file.

        Some Git versions reject a leftover zero-byte file as a
        malformed index.  The reserved pathname is kept; the file is not.
        """
        repo = _init_repo(tmp_path)
        tracked = repo / "tracked.txt"
        tracked.write_text("hello")
        _git("add", "--", "tracked.txt", cwd=repo)
        _git("commit", "-qm", "init", cwd=repo)
        active = (repo / ".git" / "index").resolve()
        created, err = create_temp_index(active)
        assert err is None
        assert created is not None
        assert not created.exists()
        try:
            init_err = initialize_temp_index(repo, isolated_git_env(created))
            assert init_err is None
            assert created.is_file()
            assert created.stat().st_size > 0
        finally:
            cleanup_temp_index(created)


@pytest.mark.unit
class TestCleanupOnExceptionPath:
    def test_helpers_restore_to_clean_state_after_partial_setup(
        self, tmp_path: Path
    ) -> None:
        repo = _init_repo(tmp_path)
        active, err = resolve_active_index(repo)
        assert err is None
        assert active is not None
        lock: Optional[Path] = None
        temp: Optional[Path] = None
        try:
            lock, lock_err = acquire_cortex_lock(repo_root=repo, active_index=active)
            assert lock_err is None
            temp, temp_err = create_temp_index(active)
            assert temp_err is None
            assert temp is not None
            raise RuntimeError("synthetic failure after setup")
        except RuntimeError:
            if temp is not None:
                cleanup_temp_index(temp)
            if lock is not None:
                release_cortex_lock(lock)
        git_dir = repo / ".git"
        leftovers = [path for path in git_dir.iterdir() if ".cortex" in path.name]
        assert leftovers == []
        assert not (git_dir / "index.lock").exists()
