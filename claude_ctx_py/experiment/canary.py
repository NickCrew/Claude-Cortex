"""Isolated record-only provider canaries excluded from benchmark scoring."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from .providers import PROVIDER_RECORD_PARSER_VERSION, replay_provider_record

CANARY_RECORD_VERSION = "provider-canary-v1"
_GIT_EXECUTABLE = shutil.which("git")
_RUN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")


class CanaryError(ValueError):
    """Raised after a canary fails closed and its evidence is persisted."""


@dataclass(frozen=True)
class CanarySpec:
    provider: str
    requested_model: str
    executable: Path
    executable_sha256: str
    cli_version: str
    argv: tuple[str, ...]
    parser_provider: str
    billing_route: str
    spec_version: str | None = None
    expected_cli_version: str | None = None
    credential_route: str | None = None
    credential_environment_names: tuple[str, ...] = ()
    safe_environment: tuple[tuple[str, str], ...] = ()
    hard_caps: tuple[tuple[str, str | int | float], ...] = ()
    configuration_path: Path | None = None
    configuration_sha256: str | None = None
    paid_canary_eligible: bool = False
    ineligibility_reasons: tuple[str, ...] = ()
    contract_sha256: str | None = None


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_path(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _canonical_bytes(value: Mapping[str, Any]) -> bytes:
    return json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace(
        "+00:00", "Z"
    )


def _write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as handle:
        os.chmod(path, 0o600)
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def _append_event(path: Path, event: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("ab") as handle:
        os.chmod(path, 0o600)
        handle.write(_canonical_bytes(event) + b"\n")
        handle.flush()
        os.fsync(handle.fileno())


def _repository_state(repository: Path) -> dict[str, Any]:
    """Hash HEAD and all tracked or untracked, non-ignored file content."""
    if not _GIT_EXECUTABLE:
        raise CanaryError("Git executable is unavailable for repository evidence")
    try:
        root = Path(
            subprocess.run(
                [_GIT_EXECUTABLE, "rev-parse", "--show-toplevel"],
                cwd=repository,
                text=True,
                capture_output=True,
                check=True,
                timeout=10,
            ).stdout.strip()
        ).resolve()
        head = subprocess.run(
            [_GIT_EXECUTABLE, "rev-parse", "HEAD"],
            cwd=root,
            text=True,
            capture_output=True,
            check=True,
            timeout=10,
        ).stdout.strip()
        listed = subprocess.run(
            [
                _GIT_EXECUTABLE,
                "ls-files",
                "--cached",
                "--others",
                "--exclude-standard",
                "-z",
            ],
            cwd=root,
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise CanaryError("canary repository must be a readable Git checkout") from exc
    digest = hashlib.sha256()
    paths = sorted(part for part in listed.split(b"\0") if part)
    for raw_path in paths:
        candidate = root / os.fsdecode(raw_path)
        digest.update(raw_path + b"\0")
        if candidate.is_symlink():
            digest.update(b"symlink\0")
            digest.update(os.readlink(candidate).encode("utf-8", "surrogateescape"))
        elif candidate.is_file():
            digest.update(b"file\0")
            digest.update(candidate.read_bytes())
        else:
            digest.update(b"missing\0")
        digest.update(b"\0")
    return {
        "repository_root": str(root),
        "head": head,
        "content_sha256": digest.hexdigest(),
        "path_count": len(paths),
    }


def _safe_spec(spec: CanarySpec) -> dict[str, Any]:
    value = asdict(spec)
    value["executable"] = str(spec.executable.resolve())
    value["argv"] = list(spec.argv)
    if spec.configuration_path is not None:
        value["configuration_path"] = str(spec.configuration_path.resolve())
    return value


def _validate_shape(spec: CanarySpec) -> None:
    if spec.provider not in {"claude", "codex", "grok-cli"}:
        raise CanaryError(f"unsupported canary provider: {spec.provider}")
    if spec.parser_provider != spec.provider:
        raise CanaryError("canary parser/provider identity mismatch")
    if sum(part.count("{nonce}") for part in spec.argv) != 1:
        raise CanaryError("canary argv must contain exactly one {nonce} placeholder")


def _failure_message(reason: str) -> str:
    return {
        "timeout": "canary timeout",
        "nonzero_exit": "canary nonzero exit",
        "malformed_provider_record": "canary provider record parse failure",
        "nonce_mismatch": "canary nonce mismatch",
        "output_limit_exceeded": "canary output limit exceeded",
        "launch_failure": "canary process launch failure",
        "repository_mutation": "canary repository mutation",
        "executable_integrity_mismatch": "canary executable integrity mismatch",
        "executable_changed": "canary executable changed during execution",
    }.get(reason, f"canary failed: {reason}")


def run_record_only_canary(
    spec: CanarySpec,
    *,
    state_dir: Path,
    repository: Path,
    run_id: str,
    nonce: str,
    timeout_seconds: int,
    max_output_bytes: int,
    environment: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run one capped invocation and persist evidence before raising on failure."""
    _validate_shape(spec)
    provider_preflight: Mapping[str, Any] | None = None
    if spec.spec_version is None:
        if not spec.billing_route.startswith("synthetic-"):
            raise CanaryError("unversioned canary specs are fixture-only")
    else:
        from .canary_specs import validate_canary_preflight

        supplied_environment = dict(environment or {})
        if set(supplied_environment) != set(spec.credential_environment_names):
            raise CanaryError("provider canary credential environment is not exact")
        provider_preflight = validate_canary_preflight(
            spec,
            observed_cli_version=None,
            credential_environment=supplied_environment,
        )
        if provider_preflight.get("paid_canary_eligible") is not True:
            raise CanaryError("provider canary preflight is not eligible for execution")
    if not _RUN_ID.fullmatch(run_id) or ".." in run_id:
        raise CanaryError("canary run_id is invalid")
    if not nonce or any(character.isspace() for character in nonce):
        raise CanaryError(
            "canary run_id and nonce must be non-empty; nonce has no spaces"
        )
    if timeout_seconds < 1 or max_output_bytes < 1:
        raise CanaryError("canary timeout and output cap must be positive")

    state_dir = state_dir.resolve()
    repository = repository.resolve()
    executable = spec.executable.resolve()
    if not executable.is_file() or _sha256_path(executable) != spec.executable_sha256:
        raise CanaryError("canary executable integrity mismatch")
    before = _repository_state(repository)
    repository_root = Path(str(before["repository_root"]))
    if state_dir == repository_root or state_dir.is_relative_to(repository_root):
        raise CanaryError("canary state directory must be outside the repository")
    run_dir = state_dir / "canaries" / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    os.chmod(state_dir, 0o700)
    os.chmod(state_dir / "canaries", 0o700)
    os.chmod(run_dir, 0o700)
    work_dir = run_dir / "work"
    home_dir = run_dir / "home"
    xdg_state_dir = run_dir / "xdg-state"
    work_dir.mkdir()
    home_dir.mkdir()
    xdg_state_dir.mkdir()
    for private_dir in (work_dir, home_dir, xdg_state_dir):
        os.chmod(private_dir, 0o700)
    events_path = state_dir / "canary-events.jsonl"
    stdout_path = run_dir / "stdout.raw"
    stderr_path = run_dir / "stderr.raw"
    record_path = run_dir / "canary-record.json"
    command = [str(executable), *(part.replace("{nonce}", nonce) for part in spec.argv)]
    _append_event(
        events_path,
        {
            "schema_version": CANARY_RECORD_VERSION,
            "event_id": f"{run_id}:001",
            "canary_run_id": run_id,
            "sequence": 1,
            "timestamp": _timestamp(),
            "event_type": "canary.started",
            "provider": spec.provider,
            "requested_model": spec.requested_model,
            "excluded_from_benchmark": True,
            "payload": {
                **_safe_spec(spec),
                "argv": command,
                "provider_preflight": provider_preflight,
                "repository_state_before": before,
                "environment_override_names": sorted((environment or {}).keys()),
            },
        },
    )

    returncode: int | None = None
    timed_out = False
    normalized: dict[str, Any] | None = None
    failure_reason: str | None = None
    started_ns = time.monotonic_ns()
    output_limited = False
    child_environment = {
        "HOME": str(home_dir),
        "PATH": "/usr/bin:/bin",
        "XDG_STATE_HOME": str(xdg_state_dir),
        "MODEL_WORKFLOW_CANARY_EVENT_LOG": str(events_path),
        "MODEL_WORKFLOW_CANARY_STATE_DIR": str(state_dir),
    }
    if spec.spec_version is not None:
        child_environment.update(dict(spec.safe_environment))
    if environment:
        child_environment.update(environment)
    with stdout_path.open("xb") as stdout_handle, stderr_path.open(
        "xb"
    ) as stderr_handle:
        os.chmod(stdout_path, 0o600)
        os.chmod(stderr_path, 0o600)
        try:
            process = subprocess.Popen(
                command,
                cwd=work_dir,
                env=child_environment,
                stdin=subprocess.DEVNULL,
                stdout=stdout_handle,
                stderr=stderr_handle,
                shell=False,
                start_new_session=True,
            )
        except OSError:
            failure_reason = "launch_failure"
        else:
            deadline = time.monotonic() + timeout_seconds
            while True:
                returncode = process.poll()
                if returncode is not None:
                    break
                if (
                    stdout_path.stat().st_size > max_output_bytes
                    or stderr_path.stat().st_size > max_output_bytes
                ):
                    output_limited = True
                    os.killpg(process.pid, signal.SIGKILL)
                    returncode = process.wait(timeout=5)
                    break
                if time.monotonic() >= deadline:
                    timed_out = True
                    os.killpg(process.pid, signal.SIGKILL)
                    returncode = process.wait(timeout=5)
                    break
                time.sleep(0.01)
        stdout_handle.flush()
        stderr_handle.flush()
        os.fsync(stdout_handle.fileno())
        os.fsync(stderr_handle.fileno())
    stdout = stdout_path.read_bytes()
    stderr = stderr_path.read_bytes()
    if failure_reason == "launch_failure":
        pass
    elif timed_out:
        failure_reason = "timeout"
    elif output_limited:
        failure_reason = "output_limit_exceeded"
    elif returncode != 0:
        failure_reason = "nonzero_exit"
    elif len(stdout) > max_output_bytes or len(stderr) > max_output_bytes:
        failure_reason = "output_limit_exceeded"
    else:
        try:
            normalized = replay_provider_record(
                spec.parser_provider,
                stdout_path,
                expected_sha256=_sha256_bytes(stdout),
            )
        except ValueError:
            failure_reason = "malformed_provider_record"
        else:
            if (normalized.get("text") or "").strip() != nonce:
                failure_reason = "nonce_mismatch"

    wall_clock_ms = (time.monotonic_ns() - started_ns) // 1_000_000
    after = _repository_state(repository)
    if after != before:
        failure_reason = "repository_mutation"
    if executable.is_file() and _sha256_path(executable) != spec.executable_sha256:
        failure_reason = "executable_changed"
    stdout_sha256 = _sha256_path(stdout_path)
    stderr_sha256 = _sha256_path(stderr_path)
    status = "passed" if failure_reason is None and normalized is not None else "failed"
    record: dict[str, Any] = {
        "record_version": CANARY_RECORD_VERSION,
        "record_type": "provider_canary",
        "canary_run_id": run_id,
        "provider": spec.provider,
        "requested_model": spec.requested_model,
        "billing_route": spec.billing_route,
        "spec_version": spec.spec_version,
        "contract_sha256": spec.contract_sha256,
        "credential_route": spec.credential_route,
        "credential_environment_names": list(spec.credential_environment_names),
        "safe_environment": list(spec.safe_environment),
        "hard_caps": list(spec.hard_caps),
        "configuration_path": (
            str(spec.configuration_path)
            if spec.configuration_path is not None
            else None
        ),
        "configuration_sha256": spec.configuration_sha256,
        "provider_preflight": provider_preflight,
        "cli_version": spec.cli_version,
        "executable": str(executable),
        "executable_sha256": spec.executable_sha256,
        "argv": command,
        "parser_version": PROVIDER_RECORD_PARSER_VERSION,
        "excluded_from_benchmark": True,
        "eligible_for_scoring": False,
        "scorer_exclusion_reason": "adapter_qualification_canary",
        "status": status,
        "verified": status == "passed",
        "failure_reason": failure_reason,
        "returncode": returncode,
        "timed_out": timed_out,
        "wall_clock_ms": wall_clock_ms,
        "stdout_path": str(stdout_path),
        "stdout_sha256": stdout_sha256,
        "stdout_bytes": stdout_path.stat().st_size,
        "stderr_path": str(stderr_path),
        "stderr_sha256": stderr_sha256,
        "stderr_bytes": stderr_path.stat().st_size,
        "normalized_record": normalized,
        "repository_state_before": before,
        "repository_state_after": after,
        "repository_before_sha256": before["content_sha256"],
        "repository_after_sha256": after["content_sha256"],
    }
    _write_bytes(record_path, _canonical_bytes(record) + b"\n")
    record_sha256 = _sha256_path(record_path)
    result = {
        **record,
        "record_path": str(record_path),
        "record_sha256": record_sha256,
        "canary_record_path": str(record_path),
        "canary_record_sha256": record_sha256,
    }
    _append_event(
        events_path,
        {
            "schema_version": CANARY_RECORD_VERSION,
            "event_id": f"{run_id}:002",
            "canary_run_id": run_id,
            "sequence": 2,
            "timestamp": _timestamp(),
            "event_type": "canary.completed" if status == "passed" else "canary.failed",
            "provider": spec.provider,
            "requested_model": spec.requested_model,
            "excluded_from_benchmark": True,
            "payload": result,
        },
    )
    if status != "passed":
        raise CanaryError(
            f"{_failure_message(str(failure_reason))}; evidence={record_path}"
        )
    return result


def replay_canary(canary_record_path: Path, *, expected_sha256: str) -> dict[str, Any]:
    """Verify a canary record and reproduce normalization without execution."""
    path = canary_record_path.resolve()
    actual_sha256 = _sha256_path(path)
    if actual_sha256 != expected_sha256:
        raise CanaryError("canary record integrity mismatch")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise CanaryError("canary record cannot be loaded") from exc
    if (
        not isinstance(record, dict)
        or record.get("record_version") != CANARY_RECORD_VERSION
    ):
        raise CanaryError("unsupported canary record version")
    if record.get("excluded_from_benchmark") is not True:
        raise CanaryError("canary record is not excluded from benchmark scoring")
    if record.get("spec_version") is not None:
        preflight = record.get("provider_preflight")
        contract_sha256 = record.get("contract_sha256")
        if (
            not isinstance(preflight, dict)
            or preflight.get("identity_verified") is not True
            or preflight.get("paid_canary_eligible") is not True
            or preflight.get("spec_version") != record.get("spec_version")
            or preflight.get("provider") != record.get("provider")
            or preflight.get("requested_model") != record.get("requested_model")
            or preflight.get("billing_route") != record.get("billing_route")
            or preflight.get("credential_route") != record.get("credential_route")
            or not isinstance(contract_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", contract_sha256)
            or preflight.get("contract_sha256") != contract_sha256
        ):
            raise CanaryError("canary provider preflight evidence is invalid")
    stdout_path = Path(str(record.get("stdout_path", "")))
    stderr_path = Path(str(record.get("stderr_path", "")))
    if (
        stdout_path.parent.resolve() != path.parent
        or stderr_path.parent.resolve() != path.parent
        or stdout_path.name != "stdout.raw"
        or stderr_path.name != "stderr.raw"
        or stdout_path.is_symlink()
        or stderr_path.is_symlink()
    ):
        raise CanaryError("canary raw artifact path is invalid")
    if _sha256_path(stdout_path) != record.get("stdout_sha256"):
        raise CanaryError("canary stdout integrity mismatch")
    if _sha256_path(stderr_path) != record.get("stderr_sha256"):
        raise CanaryError("canary stderr integrity mismatch")
    normalized = replay_provider_record(
        str(record.get("provider")),
        stdout_path,
        expected_sha256=str(record.get("stdout_sha256")),
    )
    if normalized != record.get("normalized_record"):
        raise CanaryError("canary normalized replay mismatch")
    return {
        **record,
        "replay_verified": True,
        "normalized_record": normalized,
        "record_sha256": actual_sha256,
        "canary_record_sha256": actual_sha256,
    }


def evaluate_canary_readiness(
    qualification: Mapping[str, Any],
    canary_records: Sequence[Mapping[str, Any]],
    canary_specs: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Evaluate records without mutating the frozen adapter qualification."""
    required = qualification.get("required_providers")
    if not isinstance(required, list) or not required:
        raise CanaryError("adapter qualification has no required providers")
    by_provider: dict[str, list[Mapping[str, Any]]] = {}
    for record in canary_records:
        provider = record.get("provider")
        if isinstance(provider, str):
            by_provider.setdefault(provider, []).append(record)
    provider_results: dict[str, Any] = {}
    missing: list[str] = []
    failed: list[str] = []
    for provider in required:
        matches = by_provider.get(provider, [])
        record = matches[0] if len(matches) == 1 else {}
        normalized = record.get("normalized_record")
        preflight = record.get("provider_preflight")
        frozen_spec = (
            canary_specs.get("providers", {}).get(provider, {})
            if isinstance(canary_specs, Mapping)
            else {}
        )
        digest_fields = (
            "executable_sha256",
            "stdout_sha256",
            "stderr_sha256",
            "record_sha256",
        )
        evidence_bound = (
            record.get("record_type") == "provider_canary"
            and record.get("verified") is True
            and record.get("excluded_from_benchmark") is True
            and record.get("replay_verified") is True
            and record.get("parser_version") == qualification.get("parser_version")
            and canary_specs is not None
            and canary_specs.get("status") == "frozen"
            and canary_specs.get("paid_run_ready") is True
            and record.get("spec_version") == canary_specs.get("version")
            and frozen_spec.get("paid_canary_eligible") is True
            and isinstance(frozen_spec.get("contract_sha256"), str)
            and record.get("contract_sha256") == frozen_spec.get("contract_sha256")
            and record.get("requested_model") == frozen_spec.get("requested_model")
            and record.get("billing_route") == frozen_spec.get("billing_route")
            and record.get("credential_route") == frozen_spec.get("credential_route")
            and record.get("executable_sha256")
            == frozen_spec.get("executable_sha256")
            and isinstance(preflight, Mapping)
            and preflight.get("identity_verified") is True
            and preflight.get("paid_canary_eligible") is True
            and preflight.get("spec_version") == record.get("spec_version")
            and preflight.get("contract_sha256") == record.get("contract_sha256")
            and record.get("cli_version")
            == qualification.get("providers", {}).get(provider, {}).get("cli_version")
            and record.get("returncode") == 0
            and record.get("timed_out") is False
            and record.get("repository_state_before")
            == record.get("repository_state_after")
            and isinstance(normalized, dict)
            and normalized.get("provider") == provider
            and normalized.get("model") == frozen_spec.get("expected_normalized_model")
            and normalized.get("parser_version") == qualification.get("parser_version")
            and all(
                isinstance(record.get(field), str)
                and len(str(record[field])) == 64
                for field in digest_fields
            )
            and isinstance(record.get("requested_model"), str)
            and bool(record.get("requested_model"))
            and isinstance(record.get("billing_route"), str)
            and bool(record.get("billing_route"))
        )
        passed = len(matches) == 1 and evidence_bound
        if not matches:
            missing.append(provider)
        elif not passed:
            failed.append(provider)
        provider_results[provider] = {
            "canary_passed": passed,
            "record_count": len(matches),
            "identity_status": qualification.get("providers", {})
            .get(provider, {})
            .get("identity_status"),
        }
    all_passed = all(result["canary_passed"] for result in provider_results.values())
    return {
        "all_canaries_passed": all_passed,
        "all_required_canaries_passed": all_passed,
        "paid_run_ready": bool(
            all_passed and qualification.get("paid_run_ready") is True
        ),
        "missing_providers": missing,
        "failed_providers": failed,
        "providers": provider_results,
    }
