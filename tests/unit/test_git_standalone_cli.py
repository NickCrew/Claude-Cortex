"""Tests for the separately packaged cortex-git command surface."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from claude_ctx_py.git.standalone_cli import build_parser, main


@pytest.mark.unit
class TestStandaloneParser:
    def test_exposes_initial_command_set(self) -> None:
        parser = build_parser()
        action = next(
            item
            for item in parser._actions
            if item.__class__.__name__ == "_SubParsersAction"
        )
        assert set(action.choices) == {
            "status",
            "commit",
            "patch",
            "push",
            "stash",
            "branch",
            "worktree",
            "lock",
        }

    def test_status_json_uses_versioned_contract(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        monkeypatch.chdir(tmp_path)

        code = main(["status", "--json"])

        assert code == 0
        result = json.loads(capsys.readouterr().out)
        assert result["schema_version"] == 1
        assert result["repository_root"] == str(tmp_path)
        assert result["cleanup_complete"] is True

    def test_commit_dry_run_does_not_create_commit(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        target = tmp_path / "new.txt"
        target.write_text("new\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        code = main(["commit", "feat: new", "new.txt", "--dry-run", "--json"])

        assert code == 0
        result = json.loads(capsys.readouterr().out)
        assert result["outcome"] == "ready"
        head = subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=tmp_path,
            capture_output=True,
        )
        assert head.returncode != 0

    def test_commit_json_reports_transaction_outcome(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
        subprocess.run(
            ["git", "config", "user.name", "Test User"], cwd=tmp_path, check=True
        )
        subprocess.run(
            ["git", "config", "user.email", "test@example.com"],
            cwd=tmp_path,
            check=True,
        )
        target = tmp_path / "new.txt"
        target.write_text("new\n", encoding="utf-8")
        monkeypatch.chdir(tmp_path)

        code = main(["commit", "feat: new", "new.txt", "--json"])

        assert code == 0
        result = json.loads(capsys.readouterr().out)
        assert result["schema_version"] == 1
        assert result["outcome"] == "committed"
        assert result["starting_head"] == ""
        assert result["ending_head"]
        assert result["cleanup_complete"] is True
