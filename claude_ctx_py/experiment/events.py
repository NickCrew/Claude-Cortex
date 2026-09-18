"""Append-only events and reconstruction for measured model workflows."""

from __future__ import annotations

import fcntl
import json
import os
import re
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable


SCHEMA_VERSION = "1.0"
EVENT_TYPES = {
    "run.started",
    "model_invocation.started",
    "model_invocation.completed",
    "artifact.registered",
    "verification.completed",
    "completion_claim.checked",
    "repair.requested",
    "circuit_breaker.tripped",
    "human_intervention.recorded",
    "score.completed",
    "run.completed",
}
FINAL_DISPOSITIONS = {
    "accepted",
    "accepted_after_repair",
    "escalated",
    "rejected",
    "aborted",
    "inconclusive",
}
VERIFICATION_LEVELS = {
    "mechanically_verified",
    "model_verified",
    "human_verified",
    "partially_verified",
    "not_objectively_verifiable",
}
_RFC3339_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def validate_event(event: dict[str, Any]) -> None:
    """Validate stable envelope and event-specific experiment invariants."""
    required = {
        "schema_version",
        "event_id",
        "run_id",
        "sequence",
        "timestamp",
        "event_type",
        "experiment_id",
        "workflow_version",
        "task",
        "workflow",
        "payload",
    }
    missing = sorted(required - event.keys())
    if missing:
        raise ValueError(f"event missing required fields: {', '.join(missing)}")
    if event["schema_version"] != SCHEMA_VERSION:
        raise ValueError(f"unsupported schema_version: {event['schema_version']}")
    if not isinstance(event["sequence"], int) or event["sequence"] < 1:
        raise ValueError("sequence must be a positive integer")
    if not isinstance(event["event_id"], str) or not event["event_id"]:
        raise ValueError("event_id must be a non-empty string")
    if not isinstance(event["run_id"], str) or not event["run_id"]:
        raise ValueError("run_id must be a non-empty string")
    if event["event_type"] not in EVENT_TYPES:
        raise ValueError(f"unsupported event_type: {event['event_type']}")
    if not isinstance(event["timestamp"], str) or not _RFC3339_RE.fullmatch(
        event["timestamp"]
    ):
        raise ValueError("timestamp must be RFC 3339")
    for name in ("workflow_version", "task", "workflow", "payload"):
        if not isinstance(event[name], dict):
            raise ValueError(f"{name} must be an object")

    payload = event["payload"]
    if event["event_type"] == "model_invocation.completed":
        invocation_fields = {
            "stage",
            "model",
            "model_version",
            "provider",
            "context_condition",
            "input_tokens",
            "startup_input_tokens",
            "task_input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "estimated_api_cost_usd",
            "pricing_snapshot_id",
            "cost_derivation_status",
            "wall_clock_ms",
            "status",
        }
        absent = sorted(invocation_fields - payload.keys())
        if absent:
            raise ValueError(
                "model_invocation.completed missing: " + ", ".join(absent)
            )
        if int(payload["startup_input_tokens"]) + int(
            payload["task_input_tokens"]
        ) != int(payload["input_tokens"]):
            raise ValueError(
                "startup_input_tokens plus task_input_tokens must equal input_tokens"
            )
    elif event["event_type"] == "run.completed":
        disposition = payload.get("final_disposition")
        if disposition not in FINAL_DISPOSITIONS:
            raise ValueError(f"invalid final_disposition: {disposition}")
        level = payload.get("verification_level")
        if level not in VERIFICATION_LEVELS:
            raise ValueError(f"invalid verification_level: {level}")


class EventStore:
    """Concurrency-safe JSONL event store with no implicit global writes."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    def append(self, event: dict[str, Any]) -> None:
        validate_event(event)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(event, separators=(",", ":"), sort_keys=True) + "\n"
        with self.path.open("a+", encoding="utf-8") as handle:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
            try:
                handle.seek(0)
                existing_ids: set[str] = set()
                sequences: list[int] = []
                for line_number, raw in enumerate(handle, start=1):
                    if not raw.strip():
                        continue
                    try:
                        prior = json.loads(raw)
                    except ValueError as exc:
                        raise ValueError(
                            f"refusing to append after invalid JSONL line {line_number}"
                        ) from exc
                    existing_ids.add(str(prior.get("event_id", "")))
                    if prior.get("run_id") == event["run_id"]:
                        sequences.append(int(prior.get("sequence", 0)))
                if event["event_id"] in existing_ids:
                    raise ValueError(f"duplicate event_id: {event['event_id']}")
                expected = max(sequences, default=0) + 1
                if event["sequence"] != expected:
                    raise ValueError(
                        f"run sequence must be {expected}, got {event['sequence']}"
                    )
                handle.seek(0, 2)
                handle.write(line)
                handle.flush()
                os.fsync(handle.fileno())
            finally:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    def events(self, run_id: str | None = None) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as handle:
            for line_number, raw in enumerate(handle, start=1):
                if not raw.strip():
                    continue
                try:
                    event = json.loads(raw)
                except ValueError as exc:
                    raise ValueError(
                        f"invalid JSONL at {self.path}:{line_number}"
                    ) from exc
                validate_event(event)
                if run_id is None or event["run_id"] == run_id:
                    rows.append(event)
        return rows


def _sum_int(payload: dict[str, Any], field: str) -> int:
    value = payload.get(field, 0)
    return int(value) if value is not None else 0


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def reconstruct_run(
    events: Iterable[dict[str, Any]], run_id: str
) -> dict[str, Any]:
    """Rebuild one run from raw events, never trusting reported summary totals."""
    rows = [event for event in events if event.get("run_id") == run_id]
    if not rows:
        raise ValueError(f"no events for run_id {run_id}")
    rows.sort(key=lambda event: int(event["sequence"]))
    for event in rows:
        validate_event(event)
    sequences = [int(event["sequence"]) for event in rows]
    if sequences != list(range(1, len(rows) + 1)):
        raise ValueError("run has missing or duplicate sequence numbers")
    if rows[0]["event_type"] != "run.started":
        raise ValueError("run must begin with run.started")
    if rows[-1]["event_type"] != "run.completed":
        raise ValueError("run must end with run.completed")
    if sum(event["event_type"] == "run.started" for event in rows) != 1:
        raise ValueError("run must contain exactly one run.started event")
    if sum(event["event_type"] == "run.completed" for event in rows) != 1:
        raise ValueError("run must contain exactly one run.completed event")
    for event in rows[1:]:
        for field in ("experiment_id", "workflow_version", "task", "workflow"):
            if event[field] != rows[0][field]:
                raise ValueError(f"run metadata drifted in field {field}")

    invocation_starts = {
        str(event["payload"].get("invocation_id"))
        for event in rows
        if event["event_type"] == "model_invocation.started"
    }
    invocation_completions = {
        str(event["payload"].get("invocation_id"))
        for event in rows
        if event["event_type"] == "model_invocation.completed"
        and event["payload"].get("invocation_id") is not None
    }
    if invocation_starts and invocation_starts != invocation_completions:
        raise ValueError("model invocation start/completion pairs are incomplete")

    invocations = [
        event["payload"]
        for event in rows
        if event["event_type"] == "model_invocation.completed"
    ]
    verification = [
        event["payload"]
        for event in rows
        if event["event_type"] == "verification.completed"
    ]
    claim_checks = [
        event["payload"]
        for event in rows
        if event["event_type"] == "completion_claim.checked"
    ]
    unsupported = [claim for claim in claim_checks if not claim.get("supported", False)]
    repairs = [
        event for event in rows if event["event_type"] == "repair.requested"
    ]
    breakers = [
        event["payload"]
        for event in rows
        if event["event_type"] == "circuit_breaker.tripped"
    ]
    human_events = [
        event["payload"]
        for event in rows
        if event["event_type"] == "human_intervention.recorded"
    ]
    calls_by_stage = Counter(str(call.get("stage", "unknown")) for call in invocations)
    calls_by_context = Counter(
        str(call.get("context_condition", "unknown")) for call in invocations
    )
    completed = rows[-1]["payload"]

    successful_verifications = [
        bool(item.get("verified")) for item in verification
    ]
    first_pass = successful_verifications[0] if successful_verifications else False
    final_pass = successful_verifications[-1] if successful_verifications else False

    total_model_wall_clock_ms = sum(
        _sum_int(call, "wall_clock_ms") for call in invocations
    )
    elapsed = _timestamp(rows[-1]["timestamp"]) - _timestamp(rows[0]["timestamp"])
    total_wall_clock_ms = round(elapsed.total_seconds() * 1000)
    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "experiment_id": rows[0]["experiment_id"],
        "workflow_version": rows[0]["workflow_version"],
        "task": rows[0]["task"],
        "workflow": rows[0]["workflow"],
        "events": rows,
        "number_of_model_calls": len(invocations),
        "calls_by_stage": dict(sorted(calls_by_stage.items())),
        "calls_by_context_condition": dict(sorted(calls_by_context.items())),
        "total_input_tokens": sum(
            _sum_int(call, "input_tokens") for call in invocations
        ),
        "total_output_tokens": sum(
            _sum_int(call, "output_tokens") for call in invocations
        ),
        "total_startup_input_tokens": sum(
            _sum_int(call, "startup_input_tokens") for call in invocations
        ),
        "total_task_input_tokens": sum(
            _sum_int(call, "task_input_tokens") for call in invocations
        ),
        "total_cache_read_tokens": sum(
            _sum_int(call, "cache_read_tokens") for call in invocations
        ),
        "total_cache_write_tokens": sum(
            _sum_int(call, "cache_write_tokens") for call in invocations
        ),
        "total_estimated_cost_usd": round(
            sum(float(call.get("estimated_api_cost_usd") or 0.0) for call in invocations),
            9,
        ),
        "total_wall_clock_ms": total_wall_clock_ms,
        "total_model_wall_clock_ms": total_model_wall_clock_ms,
        "first_pass_verified_success": first_pass,
        "final_verified_success": final_pass,
        "verification_count": len(verification),
        "verification_disagreement_count": sum(
            int(item.get("disagreement_count") or 0) for item in verification
        ),
        "retry_count": len(repairs),
        "circuit_breaker_count": len(breakers),
        "circuit_breaker_reasons": [item.get("reason") for item in breakers],
        "unsupported_completion_claim_count": len(unsupported),
        "unsupported_completion_claim_reasons": [
            str(item.get("reason", "unspecified")) for item in unsupported
        ],
        "human_intervention_required": bool(human_events),
        "human_interventions": human_events,
        "final_disposition": completed["final_disposition"],
        "verification_level": completed["verification_level"],
        "complete": True,
    }
