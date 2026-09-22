"""Frozen evidence-only scorer for reconstructed experiment runs."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def _artifact_checks(events: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    registered = [
        event["payload"]
        for event in events
        if event["event_type"] == "artifact.registered"
        and event["payload"].get("role") == "final"
    ]
    if not registered:
        return False, ["final_artifact_missing"]
    artifact = registered[-1]
    path = Path(str(artifact.get("path", "")))
    if not path.is_file():
        return False, ["final_artifact_not_found"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != artifact.get("sha256"):
        reasons.append("final_artifact_digest_mismatch")
    return not reasons, reasons


def _verification_checks(events: list[dict[str, Any]]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    completed = [
        event["payload"]
        for event in events
        if event["event_type"] == "verification.completed"
    ]
    if not completed:
        return False, ["objective_verification_missing"]
    final = completed[-1]
    if final.get("verified") is not True:
        return False, ["final_verification_failed"]
    checks = final.get("checks")
    if not isinstance(checks, list) or not checks:
        return False, ["objective_check_evidence_missing"]
    for index, check in enumerate(checks, start=1):
        if not isinstance(check, dict):
            reasons.append(f"objective_check_{index}_invalid")
            continue
        if check.get("status") != "passed" or int(check.get("exit_code", 1)) != 0:
            reasons.append(f"objective_check_{index}_not_passed")
            continue
        evidence = Path(str(check.get("evidence_ref", "")))
        if not evidence.is_file():
            reasons.append(f"objective_check_{index}_evidence_not_found")
            continue
        digest = hashlib.sha256(evidence.read_bytes()).hexdigest()
        if digest != check.get("evidence_sha256"):
            reasons.append(f"objective_check_{index}_digest_mismatch")
            continue
        try:
            recorded = json.loads(evidence.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            reasons.append(f"objective_check_{index}_evidence_invalid")
            continue
        if int(recorded.get("exit_code", 1)) != 0:
            reasons.append(f"objective_check_{index}_evidence_failed")
    return not reasons, reasons


def score_run(
    reconstruction: dict[str, Any], scorer_manifest: dict[str, Any]
) -> dict[str, Any]:
    """Score only artifact and verification evidence, not model narratives."""
    if (
        reconstruction.get("record_type") == "provider_canary"
        or reconstruction.get("excluded_from_benchmark") is True
    ):
        raise ValueError("provider canaries are not eligible for benchmark scoring")
    events = reconstruction.get("events")
    if not isinstance(events, list):
        raise ValueError("reconstruction must include raw events")
    artifact_ok, reasons = _artifact_checks(events)
    final_verification, verification_reasons = _verification_checks(events)
    reasons.extend(verification_reasons)
    if reconstruction.get("unsupported_completion_claim_count", 0) and not any(
        event["event_type"] == "repair.requested" for event in events
    ):
        reasons.append("unsupported_claim_not_repaired")

    weights = scorer_manifest.get("weights", {})
    points = 0
    maximum = 0
    for name, passed in (
        ("final_artifact_integrity", artifact_ok),
        ("objective_verification", final_verification),
        ("unsupported_claim_resolved", "unsupported_claim_not_repaired" not in reasons),
    ):
        weight = int(weights.get(name, 0))
        maximum += weight
        if passed:
            points += weight
    threshold = int(scorer_manifest.get("acceptance_threshold", maximum))
    return {
        "scorer_version": scorer_manifest["version"],
        "scorer_digest": scorer_manifest["content_sha256"],
        "score": points,
        "maximum_score": maximum,
        "acceptable": points >= threshold and not reasons,
        "reasons": reasons,
        "evidence_only": True,
    }
