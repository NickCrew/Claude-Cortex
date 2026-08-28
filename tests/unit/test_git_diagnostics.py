"""Real-Git tests for transaction diagnostics and recovery."""

from __future__ import annotations

import json
import hashlib
import os
import subprocess
import uuid
from pathlib import Path
from typing import Mapping, Optional

import pytest
import claude_ctx_py.git.transaction as transaction_module

from claude_ctx_py.git.diagnostics import (
    break_cortex_lock,
    lock_status,
    repository_status,
    transaction_dry_run,
)
from claude_ctx_py.git.transaction import (
    TRANSACTION_JOURNAL_SCHEMA_VERSION,
    acquire_cortex_lock,
    fingerprint_index,
    recover_transaction,
    resolve_active_index,
    transaction_journal_path,
)


def _git(
    *args: str,
    cwd: Path,
    env: Optional[Mapping[str, str]] = None,
) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        env=None if env is None else {**os.environ, **env},
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def _repo(path: Path) -> Path:
    _git("init", "-q", cwd=path)
    _git("config", "user.name", "Test User", cwd=path)
    _git("config", "user.email", "test@example.com", cwd=path)
    _git("config", "commit.gpgsign", "false", cwd=path)
    (path / "intended.txt").write_text("v1\n", encoding="utf-8")
    _git("add", "intended.txt", cwd=path)
    _git("commit", "-qm", "initial", cwd=path)
    return path


def _journal(
    repo: Path,
    active_index: Path,
    *,
    starting_head: str,
    starting_fingerprint: str,
    phase: str,
    commit_oid: str = "",
    prepared_index: str = "",
    reconcile_index: str = "",
    starting_ref: Optional[str] = None,
    reconcile_fingerprint: Optional[str] = None,
) -> Path:
    if starting_ref is None:
        starting_ref = _git("symbolic-ref", "-q", "HEAD", cwd=repo)
    unrelated = subprocess.run(
        [
            "git",
            "diff",
            "--cached",
            "--binary",
            "--",
            ".",
            ":(exclude,literal)intended.txt",
        ],
        cwd=str(repo),
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    unrelated_fingerprint = hashlib.sha256(
        unrelated.encode("utf-8", "surrogateescape")
    ).hexdigest()
    if reconcile_fingerprint is None:
        reconcile_fingerprint = (
            fingerprint_index(Path(reconcile_index)) if reconcile_index else ""
        )
    path = transaction_journal_path(active_index)
    path.write_text(
        json.dumps(
            {
                "schema_version": TRANSACTION_JOURNAL_SCHEMA_VERSION,
                "transaction_id": str(uuid.uuid4()),
                "phase": phase,
                "repository_root": str(repo),
                "active_index": str(active_index),
                "starting_head": starting_head,
                "starting_ref": starting_ref,
                "starting_fingerprint": starting_fingerprint,
                "unrelated_staged_fingerprint": unrelated_fingerprint,
                "intended_paths": ["intended.txt"],
                "commit_oid": commit_oid,
                "prepared_index": prepared_index,
                "reconcile_index": reconcile_index,
                "reconcile_fingerprint": reconcile_fingerprint,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def _published_transaction(
    repo: Path,
    *,
    with_unrelated_staging: bool = False,
) -> tuple[Path, str, str, Path, Path, Path]:
    if with_unrelated_staging:
        (repo / "unrelated.txt").write_text("staged\n", encoding="utf-8")
        _git("add", "unrelated.txt", cwd=repo)
    active_index, err = resolve_active_index(repo)
    assert err is None
    assert active_index is not None
    starting_head = _git("rev-parse", "HEAD", cwd=repo)
    starting_ref = _git("symbolic-ref", "HEAD", cwd=repo)
    starting_fingerprint = fingerprint_index(active_index)

    (repo / "intended.txt").write_text("v2\n", encoding="utf-8")
    prepared = active_index.with_name(active_index.name + ".cortex-prepared")
    prepared_env = {"GIT_INDEX_FILE": str(prepared)}
    _git("read-tree", starting_head, cwd=repo, env=prepared_env)
    _git("add", "intended.txt", cwd=repo, env=prepared_env)
    tree = _git("write-tree", cwd=repo, env=prepared_env)
    commit_oid = _git(
        "commit-tree", tree, "-p", starting_head, "-m", "recovery", cwd=repo
    )
    reconcile = active_index.with_name(active_index.name + ".cortex-reconcile")
    reconcile.write_bytes(active_index.read_bytes())
    reconcile_env = {"GIT_INDEX_FILE": str(reconcile)}
    _git("reset", "-q", commit_oid, "--", "intended.txt", cwd=repo, env=reconcile_env)
    _git("update-ref", starting_ref, commit_oid, starting_head, cwd=repo)
    journal = _journal(
        repo,
        active_index,
        starting_head=starting_head,
        starting_ref=starting_ref,
        starting_fingerprint=starting_fingerprint,
        phase="head_advanced",
        commit_oid=commit_oid,
        prepared_index=str(prepared),
        reconcile_index=str(reconcile),
    )
    return active_index, starting_head, commit_oid, prepared, reconcile, journal


@pytest.mark.unit
class TestDiagnostics:
    def test_repository_status_has_versioned_cleanup_state(
        self, tmp_path: Path
    ) -> None:
        repo = _repo(tmp_path)
        code, status = repository_status(repo)
        assert code == 0
        assert status["schema_version"] == 1
        assert status["repository_root"] == str(repo)
        assert status["head"] == _git("rev-parse", "HEAD", cwd=repo)
        assert status["staged_change_count"] == 0
        assert status["git_index_lock"]["present"] is False
        assert status["cleanup_complete"] is True

    def test_dry_run_is_read_only_and_reports_paths(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        intended = repo / "intended.txt"
        intended.write_text("v2\n", encoding="utf-8")
        head_before = _git("rev-parse", "HEAD", cwd=repo)
        index_before = (repo / ".git" / "index").read_bytes()

        code, result = transaction_dry_run(
            "commit", ["intended.txt"], repo_root=repo, cwd=repo
        )

        assert code == 0
        assert result["outcome"] == "ready"
        assert result["intended_paths"] == ["intended.txt"]
        assert _git("rev-parse", "HEAD", cwd=repo) == head_before
        assert (repo / ".git" / "index").read_bytes() == index_before

    def test_patch_dry_run_rejects_path_outside_allowlist(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        diff = (
            "diff --git a/other.txt b/other.txt\n"
            "new file mode 100644\n"
            "--- /dev/null\n"
            "+++ b/other.txt\n"
            "@@ -0,0 +1 @@\n"
            "+outside\n"
        )

        code, result = transaction_dry_run(
            "patch",
            ["intended.txt"],
            repo_root=repo,
            cwd=repo,
            diff_content=diff,
        )

        assert code == 1
        assert result["outcome"] == "rejected"
        assert "patch contains unexpected path other.txt" in result["blockers"]

    def test_lock_status_and_confirmed_break(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        active_index, err = resolve_active_index(repo)
        assert err is None
        assert active_index is not None
        lock, lock_err = acquire_cortex_lock(repo_root=repo, active_index=active_index)
        assert lock_err is None
        assert lock is not None

        code, status = lock_status(repo)
        assert code == 0
        assert status["lock"]["present"] is True
        assert status["lock"]["owner_liveness"] == "alive"

        code, message = break_cortex_lock(repo, confirm=True)
        assert code == 1
        assert "live process" in message
        lock.unlink()


@pytest.mark.unit
class TestRecovery:
    def test_recovery_requires_confirmation(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        active_index, err = resolve_active_index(repo)
        assert err is None
        assert active_index is not None
        _journal(
            repo,
            active_index,
            starting_head=_git("rev-parse", "HEAD", cwd=repo),
            starting_fingerprint=fingerprint_index(active_index),
            phase="preparing",
        )
        code, message = recover_transaction(repo)
        assert code == 2
        assert "confirmation required" in message

    def test_recovery_clears_prepublication_artifacts(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        active_index, err = resolve_active_index(repo)
        assert err is None
        assert active_index is not None
        prepared = active_index.with_name(active_index.name + ".cortex-prepared")
        prepared.write_bytes(active_index.read_bytes())
        journal = _journal(
            repo,
            active_index,
            starting_head=_git("rev-parse", "HEAD", cwd=repo),
            starting_fingerprint=fingerprint_index(active_index),
            phase="preparing",
            prepared_index=str(prepared),
        )

        code, message = recover_transaction(repo, confirm=True)

        assert code == 0
        assert "Rolled back" in message
        assert not journal.exists()
        assert not prepared.exists()

    def test_recovery_discards_unproved_prepublication_reconcile_index(
        self, tmp_path: Path
    ) -> None:
        repo = _repo(tmp_path)
        active_index, err = resolve_active_index(repo)
        assert err is None
        assert active_index is not None
        reconcile = active_index.with_name(active_index.name + ".cortex-reconcile")
        reconcile.write_bytes(b"partial untrusted index")
        journal = _journal(
            repo,
            active_index,
            starting_head=_git("rev-parse", "HEAD", cwd=repo),
            starting_fingerprint=fingerprint_index(active_index),
            phase="reconciling",
            reconcile_index=str(reconcile),
            reconcile_fingerprint="",
        )

        code, message = recover_transaction(repo, confirm=True)

        assert code == 0
        assert "Rolled back" in message
        assert not reconcile.exists()
        assert not journal.exists()

    def test_recovery_finishes_published_commit(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        active_index, err = resolve_active_index(repo)
        assert err is None
        assert active_index is not None
        starting_head = _git("rev-parse", "HEAD", cwd=repo)
        starting_fingerprint = fingerprint_index(active_index)

        intended = repo / "intended.txt"
        intended.write_text("v2\n", encoding="utf-8")
        prepared = active_index.with_name(active_index.name + ".cortex-prepared")
        prepared.write_bytes(active_index.read_bytes())
        env = {"GIT_INDEX_FILE": str(prepared)}
        _git("add", "intended.txt", cwd=repo, env=env)
        tree = _git("write-tree", cwd=repo, env=env)
        commit_oid = _git(
            "commit-tree", tree, "-p", starting_head, "-m", "recovery", cwd=repo
        )
        reconcile = active_index.with_name(active_index.name + ".cortex-reconcile")
        reconcile.write_bytes(active_index.read_bytes())
        reconcile_env = {"GIT_INDEX_FILE": str(reconcile)}
        _git(
            "reset", "-q", commit_oid, "--", "intended.txt", cwd=repo, env=reconcile_env
        )
        ref = _git("symbolic-ref", "HEAD", cwd=repo)
        _git("update-ref", ref, commit_oid, starting_head, cwd=repo)
        journal = _journal(
            repo,
            active_index,
            starting_head=starting_head,
            starting_fingerprint=starting_fingerprint,
            phase="head_advanced",
            commit_oid=commit_oid,
            prepared_index=str(prepared),
            reconcile_index=str(reconcile),
        )

        code, message = recover_transaction(repo, confirm=True)

        assert code == 0
        assert commit_oid in message
        assert not journal.exists()
        assert not prepared.exists()
        assert not reconcile.exists()
        assert _git("diff", "--cached", "--name-only", cwd=repo) == ""

    def test_recovery_refuses_a_different_starting_ref(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path)
        _git("branch", "sibling", cwd=repo)
        starting_ref = _git("symbolic-ref", "HEAD", cwd=repo)
        active_index, _start, commit_oid, _prepared, reconcile, journal = (
            _published_transaction(repo)
        )
        _git("symbolic-ref", "HEAD", "refs/heads/sibling", cwd=repo)
        active_before = active_index.read_bytes()

        code, message = recover_transaction(repo, confirm=True)

        assert code == 2
        assert "starting ref" in message
        assert journal.exists()
        assert reconcile.exists()
        assert active_index.read_bytes() == active_before
        assert _git("rev-parse", starting_ref, cwd=repo) == commit_oid

    def test_recovery_refuses_tampered_reconciliation_index(
        self, tmp_path: Path
    ) -> None:
        repo = _repo(tmp_path)
        active_index, _start, _commit, _prepared, reconcile, journal = (
            _published_transaction(repo, with_unrelated_staging=True)
        )
        reconcile_env = {"GIT_INDEX_FILE": str(reconcile)}
        _git("reset", "-q", "HEAD", "--", "unrelated.txt", cwd=repo, env=reconcile_env)
        active_before = active_index.read_bytes()

        code, message = recover_transaction(repo, confirm=True)

        assert code == 2
        assert "integrity" in message or "unrelated staged" in message
        assert journal.exists()
        assert reconcile.exists()
        assert active_index.read_bytes() == active_before
        assert set(_git("diff", "--cached", "--name-only", cwd=repo).splitlines()) == {
            "intended.txt",
            "unrelated.txt",
        }

    def test_recovery_rechecks_ref_immediately_before_index_replace(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _repo(tmp_path)
        active_index, starting_head, _commit, _prepared, reconcile, journal = (
            _published_transaction(repo)
        )
        starting_ref = _git("symbolic-ref", "HEAD", cwd=repo)
        active_before = active_index.read_bytes()

        def move_ref(*, repo_root: Path, commit_oid: str) -> None:
            del commit_oid
            _git("update-ref", starting_ref, starting_head, cwd=repo_root)

        monkeypatch.setattr(
            transaction_module, "before_recovery_index_replace", move_ref
        )

        code, message = recover_transaction(repo, confirm=True)

        assert code == 2
        assert "HEAD changed" in message
        assert journal.exists()
        assert reconcile.exists()
        assert active_index.read_bytes() == active_before
        assert _git("rev-parse", "HEAD", cwd=repo) == starting_head

    def test_recovery_rechecks_active_index_immediately_before_replace(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        repo = _repo(tmp_path)
        active_index, _start, _commit, _prepared, reconcile, journal = (
            _published_transaction(repo)
        )
        external = repo / "external.txt"
        external.write_text("external\n", encoding="utf-8")

        def replace_active(*, repo_root: Path, commit_oid: str) -> None:
            del commit_oid
            replacement = active_index.with_name("external-recovery-index")
            replacement_env = {"GIT_INDEX_FILE": str(replacement)}
            _git("read-tree", "HEAD", cwd=repo_root, env=replacement_env)
            _git("add", "external.txt", cwd=repo_root, env=replacement_env)
            os.replace(replacement, active_index)

        monkeypatch.setattr(
            transaction_module, "before_recovery_index_replace", replace_active
        )

        code, message = recover_transaction(repo, confirm=True)

        assert code == 2
        assert "active index changed" in message
        assert journal.exists()
        assert reconcile.exists()
        assert _git("diff", "--cached", "--name-only", cwd=repo) == "external.txt"
