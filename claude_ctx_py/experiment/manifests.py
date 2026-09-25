"""Integrity checks for frozen experiment manifests."""

from __future__ import annotations

import hashlib
import json
import math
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
            if manifest.get("version") == "v2":
                _validate_calibration_task(task)
    elif manifest_type == "model_workflow_scorer":
        weights = manifest.get("weights")
        contracts = manifest.get("task_class_contracts")
        if isinstance(contracts, dict) and contracts:
            for task_class, contract in contracts.items():
                if not isinstance(contract, dict) or not contract.get("contract_id"):
                    raise ValueError(
                        f"scorer task class {task_class} lacks a contract id"
                    )
                dimensions = contract.get("required_dimensions")
                if not isinstance(dimensions, list) or not dimensions:
                    raise ValueError(
                        f"scorer task class {task_class} lacks required dimensions"
                    )
            evaluator = manifest.get("evaluator")
            if not isinstance(evaluator, dict):
                raise ValueError("scorer task contracts require an evaluator")
            checker_digest = evaluator.get("checker_sha256")
            if not isinstance(checker_digest, str) or not re.fullmatch(
                r"[0-9a-f]{64}", checker_digest
            ):
                raise ValueError("scorer evaluator has invalid checker sha256")
            task_contracts = manifest.get("task_contracts")
            if not isinstance(task_contracts, dict) or not task_contracts:
                raise ValueError("scorer must define task contracts")
            for task_id, contract in task_contracts.items():
                if not isinstance(contract, dict):
                    raise ValueError(f"scorer task {task_id} has invalid contract")
                revision = contract.get("accepted_result_ref")
                if not isinstance(revision, str) or not re.fullmatch(
                    r"[0-9a-f]{40}", revision
                ):
                    raise ValueError(
                        f"scorer task {task_id} has invalid accepted revision"
                    )
                checks = contract.get("required_check_ids")
                if (
                    not isinstance(checks, list)
                    or not checks
                    or len(set(checks)) != len(checks)
                ):
                    raise ValueError(
                        f"scorer task {task_id} must define unique required checks"
                    )
                task_class = contract.get("task_class")
                class_contract = contracts.get(task_class)
                if not isinstance(class_contract, dict):
                    raise ValueError(
                        f"scorer task {task_id} references unknown task class"
                    )
                dimensions = contract.get("dimension_check_ids")
                if not isinstance(dimensions, dict) or not dimensions:
                    raise ValueError(
                        f"scorer task {task_id} must map checks to dimensions"
                    )
                known_dimensions = set(class_contract["required_dimensions"])
                if not set(dimensions).issubset(known_dimensions):
                    raise ValueError(
                        f"scorer task {task_id} maps an unknown dimension"
                    )
                mapped_checks = {
                    check_id
                    for dimension_checks in dimensions.values()
                    if isinstance(dimension_checks, list)
                    for check_id in dimension_checks
                }
                if mapped_checks != set(checks):
                    raise ValueError(
                        f"scorer task {task_id} dimension mapping must cover checks"
                    )
        else:
            if not isinstance(weights, dict) or not weights:
                raise ValueError("scorer manifest must define weights or task contracts")
            if int(manifest.get("acceptance_threshold", 0)) <= 0:
                raise ValueError("scorer acceptance threshold must be positive")
    elif manifest_type == "model_workflow_pricing":
        rates = manifest.get("rates")
        if not isinstance(rates, dict) or not rates:
            raise ValueError("pricing manifest must define model rates")
        if manifest.get("paid_run_ready") is True:
            sources = manifest.get("pricing_sources")
            if not isinstance(sources, list) or not sources:
                raise ValueError("paid pricing manifest must define pricing sources")
        for model, model_rates in rates.items():
            if not isinstance(model_rates, dict):
                raise ValueError(f"pricing rate for {model} must be an object")
            semantics = model_rates.get(
                "input_token_semantics", "includes_cache_read"
            )
            if semantics not in {"includes_cache_read", "exclusive_of_cache"}:
                raise ValueError(f"pricing rate for {model} has invalid semantics")
            for field in (
                "input_per_million",
                "output_per_million",
                "cache_read_per_million",
                "cache_write_per_million",
            ):
                value = model_rates.get(field)
                if value is not None and (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(float(value))
                    or value < 0
                ):
                    raise ValueError(f"pricing rate for {model} has invalid {field}")
    elif manifest_type == "model_workflow_adapter_qualification":
        if not isinstance(manifest.get("parser_version"), str):
            raise ValueError("adapter qualification parser version is missing")
        parser_digest = manifest.get("parser_sha256")
        if not isinstance(parser_digest, str) or not re.fullmatch(
            r"[0-9a-f]{64}", parser_digest
        ):
            raise ValueError("adapter qualification parser digest is invalid")
        required = manifest.get("required_providers")
        providers = manifest.get("providers")
        if not isinstance(required, list) or not required or len(set(required)) != len(
            required
        ):
            raise ValueError("adapter qualification requires unique providers")
        if not isinstance(providers, dict) or set(providers) != set(required):
            raise ValueError("adapter qualification provider set must be exact")
        for provider in required:
            qualification = providers[provider]
            if not isinstance(qualification, dict):
                raise ValueError(f"adapter qualification for {provider} is invalid")
            digest = qualification.get("fixture_sha256")
            if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise ValueError(f"adapter qualification for {provider} has bad digest")
            for field in ("record_replay_passed", "canary_passed"):
                if type(qualification.get(field)) is not bool:
                    raise ValueError(
                        f"adapter qualification for {provider} has invalid {field}"
                    )
    elif manifest_type == "model_workflow_canary_specs":
        builder_digest = manifest.get("builder_sha256")
        if not isinstance(builder_digest, str) or not re.fullmatch(
            r"[0-9a-f]{64}", builder_digest
        ):
            raise ValueError("canary specs builder digest is invalid")
        required = manifest.get("required_providers")
        providers = manifest.get("providers")
        if not isinstance(required, list) or not required or len(set(required)) != len(
            required
        ):
            raise ValueError("canary specs require unique providers")
        if not isinstance(providers, dict) or set(providers) != set(required):
            raise ValueError("canary specs provider set must be exact")
        for provider in required:
            spec = providers[provider]
            if not isinstance(spec, dict):
                raise ValueError(f"canary spec for {provider} is invalid")
            for field in (
                "builder",
                "expected_cli_version",
                "executable_sha256",
                "requested_model",
                "billing_route",
                "credential_route",
            ):
                if not isinstance(spec.get(field), str) or not spec[field]:
                    raise ValueError(f"canary spec for {provider} lacks {field}")
            if not re.fullmatch(r"[0-9a-f]{64}", spec["executable_sha256"]):
                raise ValueError(
                    f"canary spec for {provider} has bad executable digest"
                )
            if type(spec.get("paid_canary_eligible")) is not bool:
                raise ValueError(f"canary spec for {provider} has bad eligibility")
            reasons = spec.get("ineligibility_reasons")
            if spec["paid_canary_eligible"] is True:
                for field in ("contract_sha256", "expected_normalized_model"):
                    if not isinstance(spec.get(field), str) or not spec[field]:
                        raise ValueError(
                            f"eligible canary spec for {provider} lacks {field}"
                        )
                if not re.fullmatch(r"[0-9a-f]{64}", spec["contract_sha256"]):
                    raise ValueError(
                        f"eligible canary spec for {provider} has bad contract digest"
                    )
            if spec["paid_canary_eligible"] is False and (
                not isinstance(reasons, list) or not reasons
            ):
                raise ValueError(f"canary spec for {provider} lacks blockers")
    else:
        raise ValueError(f"unsupported manifest_type: {manifest_type}")


def _validate_calibration_task(task: dict[str, Any]) -> None:
    task_id = task.get("task_id")
    if task.get("consequence") not in {"low", "medium", "high"}:
        raise ValueError(f"task {task_id} has invalid consequence")
    for field in ("base_sha",):
        value = task.get(field)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
            raise ValueError(f"task {task_id} has invalid {field}")
    spec = task.get("task_spec")
    if not isinstance(spec, dict):
        raise ValueError(f"task {task_id} must define task_spec")
    for field in (
        "title",
        "request",
        "allowed_paths",
        "required_artifacts",
        "acceptance_criteria",
        "non_goals",
    ):
        if not spec.get(field):
            raise ValueError(f"task {task_id} task_spec missing {field}")
    spec_digest = hashlib.sha256(
        json.dumps(
            spec, separators=(",", ":"), sort_keys=True, ensure_ascii=True
        ).encode("utf-8")
    ).hexdigest()
    if spec_digest != task.get("task_reference_sha256"):
        raise ValueError(f"task {task_id} task specification digest mismatch")
