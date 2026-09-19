"""Replay and independently verify frozen calibration tasks."""

from __future__ import annotations

import hashlib
import io
import inspect
import json
import os
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import Any


_SECRET_MARKERS = (
    "ANTHROPIC",
    "AWS_",
    "BEDROCK",
    "CLAUDE",
    "CODEX",
    "GROK",
    "OPENAI",
    "XAI_",
)


def canonical_task_spec_bytes(task: dict[str, Any]) -> bytes:
    """Return the stable bytes protected by task_reference_sha256."""
    spec = task.get("task_spec")
    if not isinstance(spec, dict):
        raise ValueError(f"task {task.get('task_id')} must define task_spec")
    return json.dumps(
        spec, separators=(",", ":"), sort_keys=True, ensure_ascii=True
    ).encode("utf-8")


def task_spec_digest(task: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_task_spec_bytes(task)).hexdigest()


def validate_calibration_pair(
    corpus: dict[str, Any], scorer: dict[str, Any]
) -> None:
    tasks = {
        str(task["task_id"]): task
        for task in corpus.get("tasks", [])
        if isinstance(task, dict) and task.get("task_id")
    }
    contracts = scorer.get("task_contracts")
    if not isinstance(contracts, dict) or set(tasks) != set(contracts):
        raise ValueError("corpus tasks and scorer task contracts must match exactly")
    for task_id, task in tasks.items():
        contract = contracts[task_id]
        if contract.get("task_class") != task.get("task_class"):
            raise ValueError(f"task class mismatch for {task_id}")


def _safe_environment() -> dict[str, str]:
    allowed = {
        "LANG",
        "LC_ALL",
        "PATH",
        "PYTHONPATH",
        "SYSTEMROOT",
        "TMPDIR",
    }
    return {
        key: value
        for key, value in os.environ.items()
        if key in allowed and not any(marker in key.upper() for marker in _SECRET_MARKERS)
    }


def _git(repository: Path, *args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        ["git", *args],
        cwd=repository,
        capture_output=True,
        check=False,
    )


def _require_commit(repository: Path, revision: str) -> None:
    result = _git(repository, "cat-file", "-e", f"{revision}^{{commit}}")
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"revision is not an available commit: {revision}: {detail}")


def materialize_revision(repository: Path, revision: str, destination: Path) -> None:
    """Export one exact Git revision without creating a persistent worktree."""
    _require_commit(repository, revision)
    if destination.exists() and any(destination.iterdir()):
        raise ValueError(f"destination must be empty: {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    archive = _git(repository, "archive", "--format=tar", revision)
    if archive.returncode != 0:
        detail = archive.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"cannot archive revision {revision}: {detail}")
    root = destination.resolve()
    with tarfile.open(fileobj=io.BytesIO(archive.stdout), mode="r:") as bundle:
        for member in bundle.getmembers():
            target = (destination / member.name).resolve()
            if target != root and root not in target.parents:
                raise ValueError(f"archive path escapes destination: {member.name}")
            if member.issym():
                link_target = (target.parent / member.linkname).resolve()
                if link_target != root and root not in link_target.parents:
                    raise ValueError(f"archive link escapes destination: {member.name}")
            elif member.islnk():
                link_target = (destination / member.linkname).resolve()
                if link_target != root and root not in link_target.parents:
                    raise ValueError(f"archive link escapes destination: {member.name}")
            elif not (member.isfile() or member.isdir()):
                raise ValueError(f"unsupported archive member: {member.name}")
        if "filter" in inspect.signature(bundle.extractall).parameters:
            bundle.extractall(destination, filter="data")
        else:
            bundle.extractall(destination)


def _checker_path(corpus_path: Path, scorer: dict[str, Any]) -> Path:
    evaluator = scorer.get("evaluator")
    if not isinstance(evaluator, dict):
        raise ValueError("scorer lacks evaluator")
    relative = Path(str(evaluator.get("checker_path", "")))
    if relative.is_absolute() or ".." in relative.parts:
        raise ValueError("checker_path must stay inside the corpus directory")
    checker = (corpus_path.parent / relative).resolve()
    corpus_root = corpus_path.parent.resolve()
    if corpus_root not in checker.parents:
        raise ValueError("checker_path must stay inside the corpus directory")
    if not checker.is_file():
        raise ValueError(f"checker not found: {checker}")
    actual = hashlib.sha256(checker.read_bytes()).hexdigest()
    expected = evaluator.get("checker_sha256")
    if actual != expected:
        raise ValueError(
            f"checker integrity sha256 mismatch: expected {expected}, got {actual}"
        )
    return checker


def verify_checkout(
    checkout: Path,
    task: dict[str, Any],
    corpus_path: Path,
    scorer: dict[str, Any],
) -> dict[str, Any]:
    """Run a frozen checker and score only its structured objective results."""
    checker = _checker_path(corpus_path, scorer)
    completed = subprocess.run(
        [
            sys.executable,
            str(checker),
            "--task-id",
            str(task["task_id"]),
            "--checkout",
            str(checkout.resolve()),
        ],
        cwd=checkout,
        env=_safe_environment(),
        text=True,
        capture_output=True,
        check=False,
        timeout=60,
    )
    try:
        evidence = json.loads(completed.stdout)
    except ValueError as exc:
        raise ValueError(
            f"checker did not return JSON for {task['task_id']}: {completed.stderr.strip()}"
        ) from exc
    checks = evidence.get("checks")
    if not isinstance(checks, list):
        raise ValueError("checker evidence must contain a checks list")
    task_contract = scorer["task_contracts"].get(str(task["task_id"]))
    if not isinstance(task_contract, dict):
        raise ValueError(f"scorer has no task contract for {task['task_id']}")
    required = set(task_contract["required_check_ids"])
    seen = {
        str(check.get("check_id"))
        for check in checks
        if isinstance(check, dict)
    }
    missing = sorted(required - seen)
    failed = sorted(
        str(check.get("check_id"))
        for check in checks
        if isinstance(check, dict)
        and str(check.get("check_id")) in required
        and check.get("status") != "passed"
    )
    spec = task["task_spec"]
    missing_artifacts = sorted(
        path
        for path in spec["required_artifacts"]
        if not (checkout / path).is_file()
    )
    task_class = str(task["task_class"])
    class_contract = scorer["task_class_contracts"].get(task_class)
    if not isinstance(class_contract, dict):
        raise ValueError(f"scorer has no contract for task class {task_class}")
    acceptable = (
        completed.returncode == 0
        and not missing
        and not failed
        and not missing_artifacts
    )
    return {
        "task_id": task["task_id"],
        "task_class": task_class,
        "acceptable": acceptable,
        "checker_exit_code": completed.returncode,
        "required_check_count": len(required),
        "passed_required_check_count": len(required) - len(missing) - len(failed),
        "missing_check_ids": missing,
        "failed_check_ids": failed,
        "missing_artifacts": missing_artifacts,
        "checks": checks,
        "scoring_contract": class_contract["contract_id"],
        "scorer_version": scorer["version"],
        "scorer_digest": scorer["content_sha256"],
    }


def verify_revision(
    repository: Path,
    task: dict[str, Any],
    corpus_path: Path,
    scorer: dict[str, Any],
    revision: str,
    state_dir: Path,
) -> dict[str, Any]:
    checkout = state_dir / str(task["task_id"]) / revision[:12]
    materialize_revision(repository, revision, checkout)
    result = verify_checkout(checkout, task, corpus_path, scorer)
    changed = _git(
        repository,
        "diff",
        "--name-only",
        str(task["base_sha"]),
        revision,
    )
    if changed.returncode != 0:
        detail = changed.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"cannot inspect changed paths for {revision}: {detail}")
    changed_paths = sorted(
        line for line in changed.stdout.decode("utf-8").splitlines() if line
    )
    allowed_paths = set(task["task_spec"]["allowed_paths"])
    scope_violations = sorted(set(changed_paths) - allowed_paths)
    result["changed_paths"] = changed_paths
    result["scope_violations"] = scope_violations
    if scope_violations:
        result["acceptable"] = False
    result["revision"] = revision
    result["checkout"] = str(checkout)
    evidence_path = checkout.parent / f"verification-{revision[:12]}.json"
    evidence_path.write_text(
        json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    result["evidence_path"] = str(evidence_path)
    result["evidence_sha256"] = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
    return result
