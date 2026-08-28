"""Tests for the deprecated committer compatibility wrapper."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest


@pytest.mark.unit
@pytest.mark.skipif(os.name == "nt", reason="Bash wrapper test")
class TestCommitterDelegate:
    def test_delegates_patch_arguments_to_cortex_git(self, tmp_path: Path) -> None:
        project_root = Path(__file__).resolve().parents[2]
        fake_bin = tmp_path / "bin"
        fake_bin.mkdir()
        output = tmp_path / "arguments"
        executable = fake_bin / "cortex-git"
        executable.write_text(
            "#!/usr/bin/env bash\n" 'printf \'%s\\n\' "$@" > "$CAPTURE_PATH"\n',
            encoding="utf-8",
        )
        executable.chmod(0o755)
        env = os.environ.copy()
        env["PATH"] = f"{fake_bin}:{env['PATH']}"
        env["CAPTURE_PATH"] = str(output)

        result = subprocess.run(
            [
                str(project_root / "bin" / "committer"),
                "--patch",
                "change.diff",
                "fix: scoped",
                "src/file.py",
            ],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

        assert result.returncode == 0
        assert output.read_text(encoding="utf-8").splitlines() == [
            "patch",
            "--diff",
            "change.diff",
            "fix: scoped",
            "src/file.py",
        ]

    def test_force_refuses_git_lock_deletion(self) -> None:
        project_root = Path(__file__).resolve().parents[2]
        result = subprocess.run(
            [
                str(project_root / "bin" / "committer"),
                "--force",
                "fix: unsafe",
                "file.py",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert result.returncode == 2
        assert "no longer removes Git locks" in result.stderr
