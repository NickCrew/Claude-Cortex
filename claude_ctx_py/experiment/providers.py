"""Provider adapter primitives used by the offline experiment harness."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any


_CREDENTIAL_MARKERS = (
    "ANTHROPIC",
    "AWS_",
    "BEDROCK",
    "CLAUDE",
    "CODEX",
    "GROK",
    "OPENAI",
    "XAI_",
)


def scrubbed_provider_environment() -> dict[str, str]:
    """Return a minimal environment without cloud or provider credentials."""
    allowed = {"LANG", "LC_ALL", "PATH", "PYTHONPATH", "SYSTEMROOT", "TMPDIR"}
    return {
        key: value
        for key, value in os.environ.items()
        if key in allowed
        and not any(marker in key.upper() for marker in _CREDENTIAL_MARKERS)
    }


def invoke_fake_provider(
    executable: Path,
    *,
    expected_sha256: str,
    stage: str,
    attempt: int,
    model: str,
    request_path: Path,
    invocation_log: Path,
) -> dict[str, Any]:
    """Invoke exactly one pinned fake provider, with no discovery or fallback."""
    provider = executable.resolve()
    if not provider.is_file():
        raise ValueError(f"fake provider executable not found: {provider}")
    actual_sha256 = hashlib.sha256(provider.read_bytes()).hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError(
            "fake provider integrity sha256 mismatch: "
            f"expected {expected_sha256}, got {actual_sha256}"
        )
    completed = subprocess.run(
        [
            sys.executable,
            str(provider),
            "--stage",
            stage,
            "--attempt",
            str(attempt),
            "--model",
            model,
            "--request",
            str(request_path.resolve()),
            "--invocation-log",
            str(invocation_log.resolve()),
        ],
        env=scrubbed_provider_environment(),
        text=True,
        capture_output=True,
        check=False,
        timeout=10,
    )
    if completed.returncode != 0:
        raise ValueError(
            f"fake provider failed with exit {completed.returncode}: "
            f"{completed.stderr.strip()}"
        )
    try:
        response = json.loads(completed.stdout)
    except ValueError as exc:
        raise ValueError("fake provider returned invalid JSON") from exc
    required = {
        "provider",
        "model",
        "model_version",
        "input_tokens",
        "output_tokens",
        "cache_read_tokens",
        "cache_write_tokens",
        "wall_clock_ms",
        "status",
        "result",
    }
    missing = sorted(required - set(response))
    if missing:
        raise ValueError(f"fake provider response missing fields: {missing}")
    if response["provider"] != "fake" or response["model"] != model:
        raise ValueError("fake provider response identity mismatch")
    return response

