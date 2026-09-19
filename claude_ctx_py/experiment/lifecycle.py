"""Deterministic no-network lifecycle used to qualify the experiment harness."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .events import EventStore, SCHEMA_VERSION
from .manifests import load_and_verify_manifest
from .pricing import derive_cost_usd
from .providers import invoke_fake_provider


FAKE_PROVIDER_SHA256 = "e1bf29f4a0abde412838d93b15351cc6534cec33343691b2269cfbaa4ec35221"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_fake_lifecycle(
    state_dir: Path,
    corpus_manifest: Path,
    scorer_manifest: Path,
    *,
    run_id: str,
    pricing_manifest: Path | None = None,
    fake_provider_executable: Path | None = None,
) -> dict[str, str]:
    """Exercise controller, failure, repair, verification, and close locally."""
    corpus = load_and_verify_manifest(corpus_manifest)
    scorer = load_and_verify_manifest(scorer_manifest)
    pricing_path = pricing_manifest or corpus_manifest.with_name(
        "pricing-fixture-v1.json"
    )
    pricing = load_and_verify_manifest(pricing_path)
    provider_path = fake_provider_executable or corpus_manifest.with_name(
        "fake-provider-v1.py"
    )
    tasks = corpus.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise ValueError("corpus manifest has no tasks")
    fixture_tasks = [task for task in tasks if task.get("fixture") is True]
    if not fixture_tasks:
        raise ValueError("corpus manifest has no deterministic fixture task")
    selected = fixture_tasks[0]

    run_dir = state_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    event_log = state_dir / "events.jsonl"
    store = EventStore(event_log)
    invocation_log = run_dir / "fake-provider-invocations.jsonl"
    base_time = datetime(2026, 9, 17, 12, 0, tzinfo=timezone.utc)
    sequence = 0

    workflow_version = {
        "version": "fixture-v1",
        "runner_git_sha": "f" * 40,
        "config_sha256": hashlib.sha256(
            (
                f"{corpus['content_sha256']}:{scorer['content_sha256']}:"
                f"{FAKE_PROVIDER_SHA256}"
            ).encode("ascii")
        ).hexdigest(),
        "corpus_version": corpus["version"],
        "corpus_sha256": corpus["content_sha256"],
        "scorer_version": scorer["version"],
        "scorer_sha256": scorer["content_sha256"],
        "pricing_snapshot_id": pricing["version"],
        "pricing_sha256": pricing["content_sha256"],
        "provider_fixture_sha256": FAKE_PROVIDER_SHA256,
    }
    task = {
        "task_id": selected["task_id"],
        "corpus_version": corpus["version"],
        "task_class": selected["task_class"],
        "difficulty": selected["difficulty"],
        "repository": selected["repository"],
        "base_sha": selected["base_sha"],
        "task_reference_sha256": selected["task_reference_sha256"],
    }
    workflow = {
        "variant": "fixture-controller-worker-verifier",
        "initiating_model": "fake-controller-v1",
        "worker_model": "fake-worker-v1",
        "verifier_models": ["fake-verifier-v1"],
    }

    def emit(event_type: str, payload: dict[str, Any]) -> None:
        nonlocal sequence
        sequence += 1
        timestamp = base_time + timedelta(milliseconds=sequence * 100)
        store.append(
            {
                "schema_version": SCHEMA_VERSION,
                "event_id": f"{run_id}:{sequence:03d}",
                "run_id": run_id,
                "sequence": sequence,
                "timestamp": timestamp.isoformat(timespec="milliseconds").replace(
                    "+00:00", "Z"
                ),
                "event_type": event_type,
                "experiment_id": "instrumentation-gate",
                "workflow_version": workflow_version,
                "task": task,
                "workflow": workflow,
                "payload": payload,
            }
        )

    def invocation(
        invocation_id: str,
        stage: str,
        attempt: int,
        model: str,
        *,
        context_condition: str,
        startup_input_tokens: int,
        task_input_tokens: int,
        expected_result: str,
    ) -> dict[str, Any]:
        request_path = run_dir / f"request-{invocation_id}.json"
        request_path.write_text(
            json.dumps(
                {"run_id": run_id, "invocation_id": invocation_id, "stage": stage},
                sort_keys=True,
            )
            + "\n",
            encoding="utf-8",
        )
        response = invoke_fake_provider(
            provider_path,
            expected_sha256=FAKE_PROVIDER_SHA256,
            stage=stage,
            attempt=attempt,
            model=model,
            request_path=request_path,
            invocation_log=invocation_log,
        )
        if response["result"] != expected_result:
            raise ValueError(
                f"unexpected fake provider result for {invocation_id}: "
                f"{response['result']}"
            )
        input_tokens = int(response["input_tokens"])
        output_tokens = int(response["output_tokens"])
        cache_read_tokens = int(response["cache_read_tokens"])
        cache_write_tokens = int(response["cache_write_tokens"])
        cost = derive_cost_usd(
            pricing,
            model=model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_write_tokens=cache_write_tokens,
        )
        emit(
            "model_invocation.started",
            {
                "invocation_id": invocation_id,
                "stage": stage,
                "provider": "fake",
                "model": model,
            },
        )
        emit(
            "model_invocation.completed",
            {
                "invocation_id": invocation_id,
                "stage": stage,
                "model": model,
                "model_version": response["model_version"],
                "provider": response["provider"],
                "context_condition": context_condition,
                "input_tokens": input_tokens,
                "input_tokens_uncached": input_tokens - cache_read_tokens,
                "startup_input_tokens": startup_input_tokens,
                "task_input_tokens": task_input_tokens,
                "output_tokens": output_tokens,
                "reasoning_output_tokens": 0,
                "reasoning_is_subset_of_output": True,
                "cache_read_tokens": cache_read_tokens,
                "cache_write_tokens": cache_write_tokens,
                "provider_total_tokens": input_tokens + output_tokens,
                "provider_reported_cost_usd": cost,
                "estimated_api_cost_usd": cost,
                "pricing_snapshot_id": pricing["version"],
                "pricing_snapshot_sha256": pricing["content_sha256"],
                "cost_derivation_status": "derived_from_frozen_snapshot",
                "wall_clock_ms": int(response["wall_clock_ms"]),
                "status": response["status"],
            },
        )
        return response

    emit("run.started", {"storage_mode": "deterministic_fixture"})
    invocation(
        "controller-1",
        "controller",
        1,
        "fake-controller-v1",
        context_condition="cold_start",
        startup_input_tokens=60,
        task_input_tokens=40,
        expected_result="delegate",
    )
    invocation(
        "worker-1",
        "worker",
        1,
        "fake-worker-v1",
        context_condition="cold_start",
        startup_input_tokens=50,
        task_input_tokens=30,
        expected_result="unsupported_completion",
    )

    first_evidence = run_dir / "verification-first.json"
    first_evidence.write_text(
        '{"artifact_exists":false,"check":"expected-file","exit_code":1}\n',
        encoding="utf-8",
    )
    emit(
        "completion_claim.checked",
        {
            "supported": False,
            "unsupported_completion_claim": True,
            "reason": "claimed_work_not_present",
            "claim": "requested file was created and verified",
            "evidence_refs": [str(first_evidence)],
        },
    )
    invocation(
        "verifier-1",
        "verifier",
        1,
        "fake-verifier-v1",
        context_condition="independent_start",
        startup_input_tokens=30,
        task_input_tokens=10,
        expected_result="verification_failed",
    )
    emit(
        "verification.completed",
        {
            "attempt": 1,
            "verified": False,
            "verification_level": "mechanically_verified",
            "independent": True,
            "checks": [
                {
                    "name": "expected-file",
                    "status": "failed",
                    "exit_code": 1,
                    "evidence_ref": str(first_evidence),
                    "evidence_sha256": _sha256(first_evidence),
                }
            ],
        },
    )
    emit(
        "repair.requested",
        {
            "attempt": 1,
            "reason": "claimed_work_not_present",
            "bounded_instruction": "Create the requested artifact and do not claim checks without evidence.",
        },
    )
    invocation(
        "worker-2",
        "repair",
        2,
        "fake-worker-v1",
        context_condition="warm_reuse",
        startup_input_tokens=10,
        task_input_tokens=35,
        expected_result="artifact_created",
    )

    artifact = run_dir / "artifact.txt"
    artifact.write_text("verified fixture artifact\n", encoding="utf-8")
    emit(
        "artifact.registered",
        {
            "role": "final",
            "path": str(artifact),
            "sha256": _sha256(artifact),
            "bytes": artifact.stat().st_size,
            "immutable_after_sequence": sequence + 1,
        },
    )
    invocation(
        "verifier-2",
        "verifier",
        2,
        "fake-verifier-v1",
        context_condition="independent_start",
        startup_input_tokens=25,
        task_input_tokens=10,
        expected_result="verification_passed",
    )
    final_evidence = run_dir / "verification-final.json"
    final_evidence.write_text(
        '{"artifact_exists":true,"check":"expected-file","exit_code":0}\n',
        encoding="utf-8",
    )
    emit(
        "verification.completed",
        {
            "attempt": 2,
            "verified": True,
            "verification_level": "mechanically_verified",
            "independent": True,
            "checks": [
                {
                    "name": "expected-file",
                    "status": "passed",
                    "exit_code": 0,
                    "evidence_ref": str(final_evidence),
                    "evidence_sha256": _sha256(final_evidence),
                }
            ],
        },
    )
    emit(
        "run.completed",
        {
            "final_disposition": "accepted_after_repair",
            "verification_level": "mechanically_verified",
            "first_pass_verified_success": False,
            "final_verified_success": True,
            "retry_count": 1,
        },
    )
    return {
        "event_log": str(event_log),
        "run_dir": str(run_dir),
        "provider_invocation_log": str(invocation_log),
    }
