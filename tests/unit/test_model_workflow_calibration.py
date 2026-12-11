"""Benchmark-readiness contracts for the five-task calibration subset."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from claude_ctx_py.experiment.calibration import (
    materialize_revision,
    task_spec_digest,
    validate_calibration_pair,
    verify_revision,
)
from claude_ctx_py.experiment.manifests import (
    load_and_verify_manifest,
    manifest_digest,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = REPO_ROOT / "data/model-workflow-experiment"
CORPUS_V1 = DATA_DIR / "corpus-v1.json"
SCORER_V1 = DATA_DIR / "scorer-v1.json"
CORPUS_V2 = DATA_DIR / "corpus-v2.json"
SCORER_V2 = DATA_DIR / "scorer-v2.json"

CALIBRATION_TASKS = {
    "cortex-9506b80": {
        "task_class": "documentation",
        "accepted_revision": "48f047b4683213b152f23c2c9c376e8022e8766c",
        "base_revision": "cad5ecbd15ba9ef637658fc7abb0f49adb340c9d",
        "artifacts": {"rules/git-rules.md"},
        "required_check_ids": {
            "ticket-format-present",
            "existing-branch-guidance-preserved",
        },
    },
    "cortex-fdc77e7": {
        "task_class": "bug_investigation",
        "accepted_revision": "eef88ff0fcf95a130b8b9369a8613f45303b3b20",
        "base_revision": "48f047b4683213b152f23c2c9c376e8022e8766c",
        "artifacts": {"skills/grok-delegation/scripts/grok-dispatch.sh"},
        "required_check_ids": {
            "bash32-syntax",
            "cycle-increments",
            "dispatch-flow-preserved",
        },
    },
    "cortex-fb191c3": {
        "task_class": "refactoring",
        "accepted_revision": "6711bb33062ae29f9278b618aaf6d080b8ed73ce",
        "base_revision": "87eccb9e23ffbffc1fa1173f19e895825303fc0d",
        "artifacts": {"skills/ai-tells-scan/SKILL.md"},
        "required_check_ids": {
            "judgment-checks-delegated",
            "review-skill-named",
            "surface-scan-preserved",
        },
    },
    "cortex-7cd159c": {
        "task_class": "documentation",
        "accepted_revision": "87eccb9e23ffbffc1fa1173f19e895825303fc0d",
        "base_revision": "b0f078ec657869868227bdcb5b5d8c9e0f66cea7",
        "artifacts": {"skills/ai-tells-review/SKILL.md"},
        "required_check_ids": {
            "review-core-preserved",
            "reader-check",
            "wrong-artifact-verdict",
            "document-shape-family",
            "editing-consent-boundary",
        },
    },
    "cortex-21af6b4": {
        "task_class": "implementation_from_bounded_spec",
        "accepted_revision": "d2ff35b28b676a401cfb9371593daceaf2e1d862",
        "base_revision": "f19289cad11a10c834880ea32e0cdf98d58d9ac6",
        "artifacts": {
            "skills/agent-loops/SKILL.md",
            "skills/agent-loops/justfile",
            "skills/agent-loops/scripts/loop-metrics.py",
            "tests/unit/test_agent_loops_loop_metrics.py",
        },
        "required_check_ids": {"task-rollup", "cost-per-success"},
    },
}

EXPECTED_V1_DIGESTS = {
    CORPUS_V1: "0fbcb50fbb7dc7083ee13b9a78578bda1a40f2e426d415466659730e0f3dbcce",
    SCORER_V1: "6d4cc0675b686812ccda719fc63c13230807db8fd0a33be43aa56b8222d31c0e",
}

FORBIDDEN_SPEC_PATTERNS = (
    re.compile(r"/Users/"),
    re.compile(r"-----BEGIN [A-Z ]+PRIVATE KEY-----"),
    re.compile(r"\b(?:api[_-]?key|access[_-]?token|password)\s*[:=]", re.I),
    re.compile(r"<(?:todo|fill|insert|redacted)>", re.I),
)
FORBIDDEN_COMMAND_TOKENS = {
    "curl",
    "wget",
    "ssh",
    "scp",
    "nc",
    "ncat",
    "claude",
    "codex",
    "gemini",
    "grok",
}


def _v2_manifests() -> tuple[dict[str, Any], dict[str, Any]]:
    return load_and_verify_manifest(CORPUS_V2), load_and_verify_manifest(SCORER_V2)


def _calibration_tasks(corpus: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {task["task_id"]: task for task in corpus["tasks"]}


def _accepted_revision(scorer: dict[str, Any], task_id: str) -> str:
    return str(scorer["task_contracts"][task_id]["accepted_result_ref"])


def _write_manifest(path: Path, manifest: dict[str, Any]) -> None:
    path.write_text(json.dumps(manifest, indent=2, sort_keys=True), encoding="utf-8")


BASH32_ONLY_TASKS = frozenset({"cortex-fdc77e7"})


def _system_bash_major() -> int | None:
    run = subprocess.run(
        ["/bin/bash", "-c", 'printf %s "${BASH_VERSINFO[0]}"'],
        capture_output=True,
        text=True,
        check=False,
    )
    return int(run.stdout) if run.returncode == 0 and run.stdout.isdigit() else None


def _git(*args: str) -> str:
    result = subprocess.run(
        ["git", *args],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return result.stdout.strip()


def _tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        digest.update(path.relative_to(root).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


@pytest.mark.unit
def test_frozen_v1_manifest_content_digests_remain_immutable() -> None:
    for path, expected_digest in EXPECTED_V1_DIGESTS.items():
        manifest = load_and_verify_manifest(path)
        assert manifest["version"] == "v1"
        assert manifest["content_sha256"] == expected_digest


@pytest.mark.unit
def test_v2_freezes_exactly_the_five_task_calibration_subset() -> None:
    corpus, scorer = _v2_manifests()

    assert corpus["version"] == "v2"
    assert scorer["version"] == "v2"
    assert corpus["status"] == scorer["status"] == "frozen"
    assert corpus["paid_run_ready"] is False
    assert scorer["paid_run_ready"] is False
    assert set(_calibration_tasks(corpus)) == set(CALIBRATION_TASKS)
    assert len(corpus["tasks"]) == 5
    assert all("accepted_result_ref" not in task for task in corpus["tasks"])
    assert all("verification_contract" not in task for task in corpus["tasks"])


@pytest.mark.unit
def test_calibration_specs_are_complete_sanitized_and_provider_neutral() -> None:
    corpus, scorer = _v2_manifests()

    for task_id, task in _calibration_tasks(corpus).items():
        expected = CALIBRATION_TASKS[task_id]
        assert task["task_class"] == expected["task_class"]
        assert task["difficulty"] in {"easy", "medium", "hard"}
        assert task["consequence"] in {"low", "medium", "high"}
        specification = task["task_spec"]
        assert len(specification["title"].strip()) >= 10
        assert len(specification["request"].strip()) >= 20
        assert specification["allowed_paths"]
        assert specification["required_artifacts"]
        assert specification["acceptance_criteria"]
        assert specification["non_goals"]
        assert task_spec_digest(task) == task["task_reference_sha256"]

        serialized = json.dumps(specification, sort_keys=True)
        for pattern in FORBIDDEN_SPEC_PATTERNS:
            assert not pattern.search(serialized), (
                f"{task_id} specification contains disallowed content: "
                f"{pattern.pattern}"
            )

    consequence_levels = {
        task["consequence"] for task in _calibration_tasks(corpus).values()
    }
    assert len(consequence_levels) >= 2


@pytest.mark.unit
def test_calibration_replays_pin_exact_parent_and_reset_from_a_fresh_archive(
    tmp_path: Path,
) -> None:
    corpus, scorer = _v2_manifests()

    for task_id, task in _calibration_tasks(corpus).items():
        expected = CALIBRATION_TASKS[task_id]
        assert task["base_sha"] == expected["base_revision"]
        accepted_revision = _accepted_revision(scorer, task_id)
        assert accepted_revision == expected["accepted_revision"]
        assert _git("rev-parse", f"{accepted_revision}^") == task["base_sha"]
        assert _git("cat-file", "-t", task["base_sha"]) == "commit"
        assert _git("cat-file", "-t", accepted_revision) == "commit"

        first = tmp_path / task_id / "first"
        second = tmp_path / task_id / "reset"
        materialize_revision(REPO_ROOT, task["base_sha"], first)
        materialize_revision(REPO_ROOT, task["base_sha"], second)
        assert _tree_digest(first) == _tree_digest(second)

    assert corpus["replay_contract"] == {
        "materialization": "git_archive",
        "reset": "discard_checkout",
        "network_allowed": False,
        "provider_credentials_allowed": False,
        "checker_timeout_seconds": 60,
    }


@pytest.mark.unit
def test_calibration_declares_the_complete_historical_artifact_surface() -> None:
    corpus, scorer = _v2_manifests()

    for task_id, task in _calibration_tasks(corpus).items():
        specification = task["task_spec"]
        declared_paths = set(specification["allowed_paths"])
        assert declared_paths == CALIBRATION_TASKS[task_id]["artifacts"]
        assert set(specification["required_artifacts"]) <= declared_paths
        assert specification["required_artifacts"]
        assert all(not Path(path).is_absolute() for path in declared_paths)
        assert all(".." not in Path(path).parts for path in declared_paths)

        actual_paths = set(
            _git(
                "diff",
                "--name-only",
                task["base_sha"],
                _accepted_revision(scorer, task_id),
            ).splitlines()
        )
        assert declared_paths == actual_paths


@pytest.mark.unit
def test_scorer_v2_defines_task_specific_objective_checks() -> None:
    corpus, scorer = _v2_manifests()
    tasks = _calibration_tasks(corpus)
    validate_calibration_pair(corpus, scorer)

    assert set(scorer["task_class_contracts"]) == {
        expected["task_class"] for expected in CALIBRATION_TASKS.values()
    }
    assert scorer["scoring_policy"]["missing_check"] == "fail_closed"
    assert scorer["scoring_policy"]["checker_error"] == "fail_closed"
    assert scorer["scoring_policy"]["model_metadata_used"] is False
    assert scorer["scoring_policy"]["reasoning_transcript_used"] is False
    for task_id, task in tasks.items():
        verification = scorer["task_contracts"][task_id]
        assert verification["required_check_ids"]
        assert set(verification["required_check_ids"]) == CALIBRATION_TASKS[task_id][
            "required_check_ids"
        ]
        assert re.fullmatch(
            r"[0-9a-f]{64}", scorer["evaluator"]["checker_sha256"]
        )
        assert scorer["evaluator"]["worker_visible"] is False
        class_contract = scorer["task_class_contracts"][task["task_class"]]
        assert class_contract["contract_id"]
        assert class_contract["required_dimensions"]
        dimension_checks = verification["dimension_check_ids"]
        assert set(dimension_checks) <= set(class_contract["required_dimensions"])
        assert {
            check_id
            for check_ids in dimension_checks.values()
            for check_id in check_ids
        } == set(verification["required_check_ids"])


@pytest.mark.unit
def test_objective_checkers_are_offline_and_discriminate_base_from_accepted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    corpus, scorer = _v2_manifests()
    blocked_bin = tmp_path / "blocked-bin"
    blocked_bin.mkdir()
    (tmp_path / "home").mkdir()
    (tmp_path / "xdg-state").mkdir()
    tripwire = tmp_path / "forbidden-command-ran"
    for executable_name in FORBIDDEN_COMMAND_TOKENS:
        executable = blocked_bin / executable_name
        executable.write_text(
            "#!/bin/sh\n"
            f"touch '{tripwire}'\n"
            "exit 97\n",
            encoding="utf-8",
        )
        executable.chmod(0o755)
    execution_env = {
        key: value
        for key, value in os.environ.items()
        if not any(
            marker in key.upper()
            for marker in (
                "ANTHROPIC",
                "OPENAI",
                "XAI",
                "GROK",
                "GEMINI",
                "AWS_ACCESS_KEY",
                "AWS_SECRET",
                "AWS_SESSION_TOKEN",
            )
        )
    }
    execution_env.update(
        {
            "HOME": str(tmp_path / "home"),
            "XDG_STATE_HOME": str(tmp_path / "xdg-state"),
            "PATH": f"{blocked_bin}{os.pathsep}{os.environ['PATH']}",
            "HTTP_PROXY": "http://127.0.0.1:9",
            "HTTPS_PROXY": "http://127.0.0.1:9",
            "ALL_PROXY": "http://127.0.0.1:9",
            "NO_PROXY": "",
            "no_proxy": "",
        }
    )

    monkeypatch.setattr(os, "environ", execution_env)
    checker_source = (DATA_DIR / "calibration-checks-v1.py").read_text(
        encoding="utf-8"
    )
    assert not re.search(
        r"\b(?:requests|urllib|socket|httpx|boto3)\b", checker_source
    )
    assert not re.search(r"https?://", checker_source)

    for task_id, task in _calibration_tasks(corpus).items():
        accepted = verify_revision(
            REPO_ROOT,
            task,
            CORPUS_V2,
            scorer,
            _accepted_revision(scorer, task_id),
            tmp_path / "accepted",
        )
        base = verify_revision(
            REPO_ROOT,
            task,
            CORPUS_V2,
            scorer,
            task["base_sha"],
            tmp_path / "base",
        )
        assert accepted["acceptable"] is True, accepted
        assert accepted["missing_check_ids"] == []
        assert accepted["failed_check_ids"] == []
        assert accepted["missing_artifacts"] == []
        assert accepted["scope_violations"] == []
        if task_id in BASH32_ONLY_TASKS and _system_bash_major() != 3:
            # The base revision only fails under bash 3.2 (macOS /bin/bash).
            continue
        assert base["acceptable"] is False, (
            f"{task_id} checker does not distinguish base from accepted"
        )
    assert not tripwire.exists()


@pytest.mark.unit
def test_objective_checkers_reject_marker_only_near_misses(tmp_path: Path) -> None:
    corpus, scorer = _v2_manifests()
    tasks = _calibration_tasks(corpus)
    mutations = {
        "cortex-9506b80": (
            "rules/git-rules.md",
            "If a ticket number is known, use `ticket/<prefix>-<number>`.\n",
        ),
        "cortex-fdc77e7": (
            "skills/grok-delegation/scripts/grok-dispatch.sh",
            "#!/usr/bin/env bash\nCYCLE=$((${CYCLE_COUNT:-0} + 1))\n",
        ),
        "cortex-fb191c3": (
            "skills/ai-tells-scan/SKILL.md",
            "## What This Skill Does Not Do\nSelf-narration, decision-stamp formality, "
            "italicized rhetorical emphasis, and the coined-phrase tic belong in "
            "ai-tells-review.\n",
        ),
        "cortex-7cd159c": (
            "skills/ai-tells-review/SKILL.md",
            "## Pre-Flight: The Reader Check\nWho asked for this? Find the load-bearing "
            "claim.\n### 5. Document-Shape Reflexes\nGenre mismatch and Argument by "
            "apparatus produce wrong-artifact.\n## Why Review Stopped\nWait for consent "
            "before editing, offer a rebuild, and do not preserve the existing skeleton.\n",
        ),
        "cortex-21af6b4": (
            "skills/agent-loops/scripts/loop-metrics.py",
            "def build_tasks(rows): return [{'key':'T-1','outcome':'accepted',"
            "'task_class':'refactor','cost_usd':0.25}]\n"
            "def report(rows, group): return {'overall': {'tasks': 1, 'accepted': 1, "
            "'rejected': 0, 'cost_usd': 0.25, 'cost_per_verified': 0.25}}\n",
        ),
    }

    for task_id, (relative_path, replacement) in mutations.items():
        task = tasks[task_id]
        checkout = tmp_path / task_id
        materialize_revision(
            REPO_ROOT, _accepted_revision(scorer, task_id), checkout
        )
        (checkout / relative_path).write_text(replacement, encoding="utf-8")
        from claude_ctx_py.experiment.calibration import verify_checkout

        result = verify_checkout(checkout, task, CORPUS_V2, scorer)
        assert result["acceptable"] is False, task_id


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["corpus", "scorer"])
def test_v2_contract_validation_fails_closed_even_with_a_refreshed_digest(
    tmp_path: Path, kind: str
) -> None:
    corpus, scorer = _v2_manifests()
    manifest = copy.deepcopy(corpus if kind == "corpus" else scorer)
    if kind == "corpus":
        selected = manifest["tasks"][0]
        del selected["task_spec"]["acceptance_criteria"]
    else:
        selected_id = next(iter(manifest["task_contracts"]))
        manifest["task_contracts"][selected_id]["required_check_ids"] = []
    manifest["content_sha256"] = manifest_digest(manifest)
    path = tmp_path / f"{kind}-v2-invalid.json"
    _write_manifest(path, manifest)

    with pytest.raises(
        ValueError,
        match="specification|acceptance|objective|check|dimension|contract",
    ):
        load_and_verify_manifest(path)


@pytest.mark.unit
@pytest.mark.parametrize("kind", ["corpus", "scorer"])
def test_nested_v2_change_with_stale_digest_is_rejected(
    tmp_path: Path, kind: str
) -> None:
    corpus, scorer = _v2_manifests()
    manifest = copy.deepcopy(corpus if kind == "corpus" else scorer)
    if kind == "corpus":
        manifest["tasks"].reverse()
    else:
        selected_class = next(iter(manifest["task_class_contracts"]))
        manifest["task_class_contracts"][selected_class]["contract_id"] = "v999"
    path = tmp_path / f"{kind}-v2-stale-digest.json"
    _write_manifest(path, manifest)

    with pytest.raises(ValueError, match="integrity|sha256|digest"):
        load_and_verify_manifest(path)
