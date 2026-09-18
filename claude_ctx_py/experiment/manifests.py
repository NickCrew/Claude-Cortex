"""Integrity checks for frozen experiment manifests."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any


def canonical_manifest_bytes(manifest: dict[str, Any]) -> bytes:
    content = {key: value for key, value in manifest.items() if key != "content_sha256"}
    return json.dumps(
        content, separators=(",", ":"), sort_keys=True, ensure_ascii=True
    ).encode("utf-8")


def manifest_digest(manifest: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_manifest_bytes(manifest)).hexdigest()


def load_and_verify_manifest(path: Path | str) -> dict[str, Any]:
    source = Path(path)
    try:
        manifest = json.loads(source.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot load manifest {source}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("manifest must be a JSON object")
    for field in ("manifest_type", "version", "status", "content_sha256"):
        if not manifest.get(field):
            raise ValueError(f"manifest missing {field}")
    if manifest["status"] != "frozen":
        raise ValueError("manifest status must be frozen")
    actual = manifest_digest(manifest)
    if actual != manifest["content_sha256"]:
        raise ValueError(
            "manifest integrity sha256 mismatch: "
            f"expected {manifest['content_sha256']}, got {actual}"
        )
    _validate_manifest_contract(manifest)
    return manifest


def _validate_manifest_contract(manifest: dict[str, Any]) -> None:
    manifest_type = manifest["manifest_type"]
    if manifest_type == "model_workflow_corpus":
        tasks = manifest.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            raise ValueError("corpus manifest must contain tasks")
        task_ids = [task.get("task_id") for task in tasks if isinstance(task, dict)]
        if len(task_ids) != len(tasks) or len(set(task_ids)) != len(task_ids):
            raise ValueError("corpus task ids must be present and unique")
        for task in tasks:
            digest = task.get("task_reference_sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(
                    f"task {task.get('task_id')} has invalid task reference sha256"
                )
            if task.get("difficulty") not in {"easy", "medium", "hard"}:
                raise ValueError(f"task {task.get('task_id')} has invalid difficulty")
    elif manifest_type == "model_workflow_scorer":
        weights = manifest.get("weights")
        if not isinstance(weights, dict) or not weights:
            raise ValueError("scorer manifest must define weights")
        if int(manifest.get("acceptance_threshold", 0)) <= 0:
            raise ValueError("scorer acceptance threshold must be positive")
    elif manifest_type == "model_workflow_pricing":
        rates = manifest.get("rates")
        if not isinstance(rates, dict) or not rates:
            raise ValueError("pricing manifest must define model rates")
    else:
        raise ValueError(f"unsupported manifest_type: {manifest_type}")
