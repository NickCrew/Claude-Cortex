"""Keep the Windows-safe standalone package copy byte-identical to core."""

from pathlib import Path

import pytest


@pytest.mark.unit
def test_standalone_git_package_matches_core_source() -> None:
    root = Path(__file__).resolve().parents[2]
    core = root / "claude_ctx_py" / "git"
    standalone = root / "packages" / "cortex-git" / "src" / "cortex_git"
    core_files = {path.name: path.read_bytes() for path in core.glob("*.py")}
    standalone_files = {
        path.name: path.read_bytes() for path in standalone.glob("*.py")
    }
    assert standalone_files == core_files
