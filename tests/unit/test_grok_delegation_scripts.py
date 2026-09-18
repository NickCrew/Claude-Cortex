"""Unit tests for the grok-delegation worktree and dispatch scripts.

The dispatch tests stub the `grok` CLI with a shell script that records its
argv and emits a canned JSON envelope, so the whole loop can be exercised
without network access or spend.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
from pathlib import Path

import pytest


REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "skills/grok-delegation/scripts"
WORKTREE_SH = SCRIPTS / "grok-worktree.sh"
DISPATCH_SH = SCRIPTS / "grok-dispatch.sh"
VERIFY_SH = SCRIPTS / "grok-verify.sh"
COMMON_SH = SCRIPTS / "grok-common.sh"


def _write_executable(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


def _run(
    args: list[str],
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        args,
        cwd=cwd,
        env=env or _base_env(),
        text=True,
        capture_output=True,
        check=False,
    )


def _base_env(extra_path: Path | None = None) -> dict[str, str]:
    env = dict(os.environ)
    if extra_path is not None:
        env["PATH"] = f"{extra_path}{os.pathsep}{env['PATH']}"
    # Keep git deterministic and independent of the developer's config.
    env.update(
        {
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )
    return env


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    env = _base_env()
    subprocess.run(["git", "init", "-q", "."], cwd=repo, env=env, check=True)
    (repo / "net.py").write_text("def parse_port(raw):\n    return int(raw)\n")
    (repo / ".gitignore").write_text(".grok-work/\n.agents/\n")
    subprocess.run(["git", "add", "-A"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=repo, env=env, check=True)
    return repo


def _stub_grok(bin_dir: Path, envelope: dict[str, object], *, edit: str = "") -> Path:
    """Install a fake `grok` that logs argv and writes a JSON envelope."""
    argv_log = bin_dir / "grok-argv.log"
    envelope_json = json.dumps(envelope)
    # The stub reads --cwd out of its own argv so it can mimic grok editing
    # files inside the worktree.
    _write_executable(
        bin_dir / "grok",
        f"""#!/usr/bin/env bash
if [[ "$1" == "models" ]]; then
  echo "You are logged in with grok.com."
  echo "Default model: grok-4.5"
  exit 0
fi
printf '%s\\n' "$*" >> {argv_log!s}
target_cwd=""
prev=""
for arg in "$@"; do
  if [[ "$prev" == "--cwd" ]]; then target_cwd="$arg"; fi
  prev="$arg"
done
if [[ -n "{edit}" && -n "$target_cwd" ]]; then
  printf '%s' {edit!r} > "$target_cwd/net.py"
fi
cat <<'ENVELOPE'
{envelope_json}
ENVELOPE
""",
    )
    return argv_log


def _envelope(**overrides: object) -> dict[str, object]:
    envelope: dict[str, object] = {
        "text": "Did the thing.",
        "stopReason": "end_turn",
        "sessionId": "11111111-2222-3333-4444-555555555555",
        "num_turns": 4,
        "total_cost_usd": 0.0123,
        "usage": {"total_tokens": 4242},
    }
    envelope.update(overrides)
    return envelope


def _state(repo: Path, slug: str) -> dict[str, object]:
    path = repo / ".agents" / "grok" / slug / "state.json"
    return json.loads(path.read_text(encoding="utf-8"))


def _mark_dispatch_complete(
    repo: Path, slug: str, *, cycle: int = 1, stop_reason: str = "end_turn"
) -> None:
    path = repo / ".agents" / "grok" / slug / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["cycle_count"] = cycle
    state["last_stop_reason"] = stop_reason
    path.write_text(json.dumps(state), encoding="utf-8")


# --- worktree lifecycle -------------------------------------------------


@pytest.mark.unit
def test_create_makes_worktree_branch_and_state(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)

    result = _run([str(WORKTREE_SH), "create", "fix-ports"], cwd=repo)

    assert result.returncode == 0, result.stderr
    worktree = Path(result.stdout.strip())
    assert worktree.is_dir()
    assert worktree == repo / ".grok-work" / "fix-ports"

    branches = subprocess.run(
        ["git", "branch", "--format=%(refname:short)"],
        cwd=repo,
        env=_base_env(),
        text=True,
        capture_output=True,
        check=True,
    ).stdout.split()
    assert "grok/fix-ports" in branches

    state = _state(repo, "fix-ports")
    assert state["slug"] == "fix-ports"
    assert state["branch"] == "grok/fix-ports"
    assert state["landed"] is False
    assert state["cycle_count"] == 0
    assert state["run_id"]
    assert len(state["base_sha"]) == 40

    run_id = _run([str(WORKTREE_SH), "run-id", "fix-ports"], cwd=repo)
    assert run_id.returncode == 0
    assert run_id.stdout.strip() == state["run_id"]


@pytest.mark.unit
@pytest.mark.parametrize("slug", ["Bad-Slug", "has space", "-leading", "", "a" * 65])
def test_create_rejects_invalid_slugs(tmp_path: Path, slug: str) -> None:
    repo = _init_repo(tmp_path)

    result = _run([str(WORKTREE_SH), "create", slug], cwd=repo)

    assert result.returncode != 0
    assert "slug" in result.stderr.lower()


@pytest.mark.unit
def test_create_refuses_to_clobber_existing_task(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    assert _run([str(WORKTREE_SH), "create", "dup"], cwd=repo).returncode == 0

    result = _run([str(WORKTREE_SH), "create", "dup"], cwd=repo)

    assert result.returncode != 0
    assert "already exists" in result.stderr


@pytest.mark.unit
def test_create_honors_explicit_base_ref(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    env = _base_env()
    first = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    ).stdout.strip()
    (repo / "net.py").write_text("def parse_port(raw):\n    return raw\n")
    subprocess.run(["git", "commit", "-qam", "second"], cwd=repo, env=env, check=True)

    result = _run([str(WORKTREE_SH), "create", "based", "--ref", first], cwd=repo)

    assert result.returncode == 0, result.stderr
    assert _state(repo, "based")["base_sha"] == first


@pytest.mark.unit
def test_diff_includes_files_grok_created(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "adds-file"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "brand_new.py").write_text("VALUE = 1\n")

    result = _run([str(WORKTREE_SH), "diff", "adds-file"], cwd=repo)

    assert result.returncode == 0, result.stderr
    assert "brand_new.py" in result.stdout
    assert "+VALUE = 1" in result.stdout


@pytest.mark.unit
def test_repo_root_resolves_main_tree_from_inside_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "inner"], cwd=repo)
    worktree = Path(out.stdout.strip())

    # Called from inside the linked worktree, the script must still find the
    # main checkout's state directory rather than treating the worktree as root.
    result = _run([str(WORKTREE_SH), "status", "inner"], cwd=worktree)

    assert result.returncode == 0, result.stderr
    assert "slug:      inner" in result.stdout


@pytest.mark.unit
def test_land_applies_changes_without_staging_them(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "landing"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("def parse_port(raw):\n    return 443\n")
    (worktree / "extra.py").write_text("EXTRA = True\n")

    result = _run([str(WORKTREE_SH), "land", "landing"], cwd=repo)

    assert result.returncode == 0, result.stderr
    assert (repo / "net.py").read_text() == "def parse_port(raw):\n    return 443\n"
    assert (repo / "extra.py").read_text() == "EXTRA = True\n"

    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=repo,
        env=_base_env(),
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    assert " M net.py" in status
    assert "?? extra.py" in status

    # Landing must never stage. An empty cached diff is the precise assertion:
    # the index still matches HEAD, so `cortex git commit` decides what goes in.
    staged = subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=repo,
        env=_base_env(),
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    assert staged.strip() == ""
    assert _state(repo, "landing")["landed"] is True


@pytest.mark.unit
def test_land_dry_run_does_not_touch_working_tree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "dry"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    before = (repo / "net.py").read_text()

    result = _run([str(WORKTREE_SH), "land", "dry", "--dry-run"], cwd=repo)

    assert result.returncode == 0, result.stderr
    assert (repo / "net.py").read_text() == before
    assert _state(repo, "dry")["landed"] is False


@pytest.mark.unit
def test_land_fails_when_grok_changed_nothing(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "empty"], cwd=repo)

    result = _run([str(WORKTREE_SH), "land", "empty"], cwd=repo)

    assert result.returncode != 0
    assert "no changes" in result.stderr.lower()


@pytest.mark.unit
def test_remove_refuses_unlanded_work_without_force(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "unlanded"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("work in progress\n")

    result = _run([str(WORKTREE_SH), "remove", "unlanded"], cwd=repo)

    assert result.returncode != 0
    assert "never landed" in result.stderr
    assert worktree.is_dir()


@pytest.mark.unit
def test_remove_force_discards_worktree_and_branch(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "discard"], cwd=repo)
    worktree = Path(out.stdout.strip())

    result = _run([str(WORKTREE_SH), "remove", "discard", "--force"], cwd=repo)

    assert result.returncode == 0, result.stderr
    assert not worktree.exists()
    branches = subprocess.run(
        ["git", "branch", "--format=%(refname:short)"],
        cwd=repo,
        env=_base_env(),
        text=True,
        capture_output=True,
        check=True,
    ).stdout.split()
    assert "grok/discard" not in branches


@pytest.mark.unit
def test_commands_fail_clearly_for_unknown_slug(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)

    result = _run([str(WORKTREE_SH), "status", "never-created"], cwd=repo)

    assert result.returncode != 0
    assert "No grok task state" in result.stderr


# --- dispatch -----------------------------------------------------------


@pytest.mark.unit
def test_dispatch_starts_new_session_with_default_deny_rules(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "cycle"], cwd=repo)
    bin_dir = tmp_path / "bin"
    argv_log = _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")

    result = _run(
        [str(DISPATCH_SH), "--slug", "cycle", "--prompt-file", str(prompt)],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode == 0, result.stderr
    argv = argv_log.read_text()
    assert "--always-approve" in argv
    assert "--output-format json" in argv
    assert "--session-id" in argv
    assert "--resume" not in argv
    for rule in ("git push", "git commit", "git add", "git atomic", "sudo"):
        assert f"Bash({rule}:*)" in argv

    report = Path(result.stdout.strip())
    assert report.name == "cycle-1.md"
    assert "Did the thing." in report.read_text()


@pytest.mark.unit
def test_dispatch_records_cycle_metadata_in_state(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "meta"], cwd=repo)
    bin_dir = tmp_path / "bin"
    _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")

    result = _run(
        [str(DISPATCH_SH), "--slug", "meta", "--prompt-file", str(prompt)],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode == 0, result.stderr
    state = _state(repo, "meta")
    assert state["cycle_count"] == 1
    assert state["session_id"] == "11111111-2222-3333-4444-555555555555"
    assert state["last_stop_reason"] == "end_turn"
    cycle = state["cycles"][0]
    assert cycle["cycle"] == 1
    assert cycle["turns"] == 4
    assert cycle["cost_usd"] == pytest.approx(0.0123)
    assert cycle["total_tokens"] == 4242
    assert cycle["input_tokens"] is None
    assert cycle["output_tokens"] is None
    assert cycle["token_breakdown_status"] == "unavailable"
    assert cycle["run_id"] == state["run_id"]


@pytest.mark.unit
def test_dispatch_resumes_recorded_session_on_later_cycles(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "resumes"], cwd=repo)
    bin_dir = tmp_path / "bin"
    argv_log = _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")
    env = _base_env(bin_dir)

    first = _run(
        [str(DISPATCH_SH), "--slug", "resumes", "--prompt-file", str(prompt)],
        cwd=repo,
        env=env,
    )
    assert first.returncode == 0, first.stderr

    second = _run(
        [str(DISPATCH_SH), "--slug", "resumes", "--prompt-file", str(prompt)],
        cwd=repo,
        env=env,
    )

    assert second.returncode == 0, second.stderr
    invocations = argv_log.read_text().strip().splitlines()
    assert "--session-id" in invocations[0]
    assert "--resume 11111111-2222-3333-4444-555555555555" in invocations[1]
    assert Path(second.stdout.strip()).name == "cycle-2.md"
    assert _state(repo, "resumes")["cycle_count"] == 2


@pytest.mark.unit
def test_dispatch_trips_circuit_breaker_before_a_fourth_cycle(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "breaker"], cwd=repo)
    _mark_dispatch_complete(repo, "breaker", cycle=3)
    bin_dir = tmp_path / "bin"
    argv_log = _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text("Try one more time.\n", encoding="utf-8")

    result = _run(
        [str(DISPATCH_SH), "--slug", "breaker", "--prompt-file", str(prompt)],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode != 0
    assert "circuit breaker" in result.stderr.lower()
    assert not argv_log.exists(), "the provider must not run after three cycles"
    assert _state(repo, "breaker")["cycle_count"] == 3


@pytest.mark.unit
@pytest.mark.parametrize("stop_reason", ["cancelled", "max_turns"])
def test_dispatch_fails_when_grok_stops_early(tmp_path: Path, stop_reason: str) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "early"], cwd=repo)
    bin_dir = tmp_path / "bin"
    _stub_grok(bin_dir, _envelope(stopReason=stop_reason))
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")

    result = _run(
        [str(DISPATCH_SH), "--slug", "early", "--prompt-file", str(prompt)],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode != 0
    assert stop_reason in result.stderr
    assert "incomplete" in result.stderr
    # The cycle is still recorded so the failure is auditable.
    assert _state(repo, "early")["cycles"][0]["stop_reason"] == stop_reason


@pytest.mark.unit
def test_dispatch_no_default_deny_drops_builtin_rules(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "nodeny"], cwd=repo)
    bin_dir = tmp_path / "bin"
    argv_log = _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")

    result = _run(
        [
            str(DISPATCH_SH),
            "--slug",
            "nodeny",
            "--prompt-file",
            str(prompt),
            "--no-default-deny",
            "--deny",
            "Bash(curl:*)",
        ],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode == 0, result.stderr
    argv = argv_log.read_text()
    assert "Bash(git push:*)" not in argv
    assert "Bash(curl:*)" in argv


@pytest.mark.unit
def test_dispatch_dry_run_does_not_invoke_grok(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "dryrun"], cwd=repo)
    bin_dir = tmp_path / "bin"
    argv_log = _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")

    result = _run(
        [
            str(DISPATCH_SH),
            "--slug",
            "dryrun",
            "--prompt-file",
            str(prompt),
            "--dry-run",
        ],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode == 0, result.stderr
    assert "Command:  grok --prompt-file" in result.stdout
    assert not argv_log.exists()
    assert _state(repo, "dryrun")["cycle_count"] == 0


@pytest.mark.unit
def test_dispatch_passes_model_and_effort_overrides(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "tuned"], cwd=repo)
    bin_dir = tmp_path / "bin"
    argv_log = _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")

    result = _run(
        [
            str(DISPATCH_SH),
            "--slug",
            "tuned",
            "--prompt-file",
            str(prompt),
            "--model",
            "grok-4.5",
            "--effort",
            "high",
            "--max-turns",
            "7",
        ],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode == 0, result.stderr
    argv = argv_log.read_text()
    assert "--model grok-4.5" in argv
    assert "--reasoning-effort high" in argv
    assert "--max-turns 7" in argv


@pytest.mark.unit
@pytest.mark.parametrize("content", ["", "   \n"])
def test_dispatch_rejects_empty_prompt_file(tmp_path: Path, content: str) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "blank"], cwd=repo)
    bin_dir = tmp_path / "bin"
    argv_log = _stub_grok(bin_dir, _envelope())
    prompt = repo / "spec.md"
    prompt.write_text(content)

    result = _run(
        [str(DISPATCH_SH), "--slug", "blank", "--prompt-file", str(prompt)],
        cwd=repo,
        env=_base_env(bin_dir),
    )

    assert result.returncode != 0
    assert "Prompt file is empty" in result.stderr
    # Rejected before spending a session.
    assert not argv_log.exists()


@pytest.mark.unit
def test_dispatch_requires_existing_task(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    prompt = repo / "spec.md"
    prompt.write_text("Do the thing.\n")

    result = _run(
        [str(DISPATCH_SH), "--slug", "missing", "--prompt-file", str(prompt)],
        cwd=repo,
    )

    assert result.returncode != 0
    assert "No grok task state" in result.stderr


# --- independent verification -----------------------------------------


@pytest.mark.unit
def test_verify_captures_diff_scope_and_fresh_check(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "verified"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("def parse_port(raw):\n    return 443\n")
    _mark_dispatch_complete(repo, "verified")

    result = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "verified",
            "--allow",
            "net.py",
            "--check",
            "python3 -c \"compile(open('net.py').read(), 'net.py', 'exec')\"",
            "--allow-worker-code-execution",
        ],
        cwd=repo,
    )

    assert result.returncode == 0, result.stderr
    report = Path(result.stdout.strip())
    assert report.name == "evidence-cycle-1.md"
    content = report.read_text(encoding="utf-8")
    assert "`net.py`" in content
    assert "## Pre-check scope\n\nPASS" in content
    assert "Exit code: 0" in content
    patch = (report.parent / "diff-cycle-1.patch").read_text(encoding="utf-8")
    assert "+    return 443" in patch


@pytest.mark.unit
def test_verify_rejects_out_of_scope_file(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "scope"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    (worktree / "extra.py").write_text("EXTRA = True\n")
    _mark_dispatch_complete(repo, "scope")

    result = _run(
        [str(VERIFY_SH), "--slug", "scope", "--allow", "net.py"],
        cwd=repo,
    )

    assert result.returncode != 0
    report = repo / ".agents/grok/scope/verification/evidence-cycle-1.md"
    assert "Out of scope: `extra.py`" in report.read_text(encoding="utf-8")


@pytest.mark.unit
def test_verify_rejects_empty_worker_diff(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "unchanged"], cwd=repo)
    _mark_dispatch_complete(repo, "unchanged")

    result = _run([str(VERIFY_SH), "--slug", "unchanged"], cwd=repo)

    assert result.returncode != 0
    assert "no file changes" in result.stderr.lower()


@pytest.mark.unit
def test_verify_records_and_fails_fresh_check(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "check-fails"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    _mark_dispatch_complete(repo, "check-fails")

    result = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "check-fails",
            "--allow",
            "net.py",
            "--check",
            "echo expected-failure; exit 7",
            "--allow-worker-code-execution",
        ],
        cwd=repo,
    )

    assert result.returncode != 0
    report = repo / ".agents/grok/check-fails/verification/evidence-cycle-1.md"
    assert "Exit code: 7" in report.read_text(encoding="utf-8")
    log = report.parent / "check-1-1.log"
    assert "expected-failure" in log.read_text(encoding="utf-8")


@pytest.mark.unit
def test_verify_rejects_worker_commit(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "committed"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    subprocess.run(
        ["git", "commit", "-qam", "worker commit"],
        cwd=worktree,
        env=_base_env(),
        check=True,
    )
    _mark_dispatch_complete(repo, "committed")

    result = _run([str(VERIFY_SH), "--slug", "committed"], cwd=repo)

    assert result.returncode != 0
    assert "moved HEAD" in result.stderr


@pytest.mark.unit
def test_verify_rejects_worker_staging(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "staged"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    subprocess.run(
        ["git", "add", "net.py"],
        cwd=worktree,
        env=_base_env(),
        check=True,
    )
    _mark_dispatch_complete(repo, "staged")

    result = _run([str(VERIFY_SH), "--slug", "staged"], cwd=repo)

    assert result.returncode != 0
    assert "staged file content" in result.stderr


@pytest.mark.unit
def test_verify_requires_completed_dispatch(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "not-dispatched"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")

    result = _run([str(VERIFY_SH), "--slug", "not-dispatched"], cwd=repo)

    assert result.returncode != 0
    assert "No completed Grok dispatch" in result.stderr


@pytest.mark.unit
@pytest.mark.parametrize(
    ("cycle", "stop_reason"),
    [(1, "cancelled"), (1, "error"), (1, ""), (0, "end_turn")],
)
def test_verify_rejects_incomplete_dispatch_state(
    tmp_path: Path, cycle: int, stop_reason: str
) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "bad-dispatch"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    _mark_dispatch_complete(repo, "bad-dispatch", cycle=cycle, stop_reason=stop_reason)

    result = _run([str(VERIFY_SH), "--slug", "bad-dispatch"], cwd=repo)

    assert result.returncode != 0
    assert "No completed Grok dispatch" in result.stderr


@pytest.mark.unit
def test_verify_requires_explicit_worker_code_execution_ack(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "no-exec-ack"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    _mark_dispatch_complete(repo, "no-exec-ack")

    result = _run(
        [str(VERIFY_SH), "--slug", "no-exec-ack", "--check", "true"],
        cwd=repo,
    )

    assert result.returncode != 0
    assert "may execute code" in result.stderr
    assert "does not sandbox" in result.stderr


@pytest.mark.unit
@pytest.mark.parametrize("option", ["--slug", "--allow", "--check"])
def test_verify_flags_require_values(tmp_path: Path, option: str) -> None:
    repo = _init_repo(tmp_path)

    result = _run([str(VERIFY_SH), option], cwd=repo)

    assert result.returncode != 0
    assert f"{option} requires a value" in result.stderr


@pytest.mark.unit
@pytest.mark.parametrize("unsafe", ["../outside.py", "dir/../outside.py", "/tmp/x"])
def test_verify_rejects_unsafe_allowed_paths(tmp_path: Path, unsafe: str) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "unsafe-path"], cwd=repo)
    _mark_dispatch_complete(repo, "unsafe-path")

    result = _run(
        [str(VERIFY_SH), "--slug", "unsafe-path", "--allow", unsafe],
        cwd=repo,
    )

    assert result.returncode != 0
    assert "safe repository-relative path" in result.stderr


@pytest.mark.unit
def test_verify_distinguishes_exact_path_from_directory_prefix(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "prefix"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "src").mkdir()
    (worktree / "src/parser.py").write_text("VALUE = 1\n")
    _mark_dispatch_complete(repo, "prefix")

    exact = _run(
        [str(VERIFY_SH), "--slug", "prefix", "--allow", "src"],
        cwd=repo,
    )
    prefix = _run(
        [str(VERIFY_SH), "--slug", "prefix", "--allow", "src/"],
        cwd=repo,
    )

    assert exact.returncode != 0
    assert prefix.returncode == 0, prefix.stderr


@pytest.mark.unit
def test_verify_accepts_repeated_allow_paths_and_rejects_sibling(
    tmp_path: Path,
) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "multi-allow"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    (worktree / "docs").mkdir()
    (worktree / "docs/parser.md").write_text("documented\n")
    _mark_dispatch_complete(repo, "multi-allow")

    accepted = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "multi-allow",
            "--allow",
            "net.py",
            "--allow",
            "docs/parser.md",
        ],
        cwd=repo,
    )
    rejected = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "multi-allow",
            "--allow",
            "net.py",
            "--allow",
            "docs/other.md",
        ],
        cwd=repo,
    )

    assert accepted.returncode == 0, accepted.stderr
    assert rejected.returncode != 0
    assert "Out of scope: `docs/parser.md`" in (
        repo / ".agents/grok/multi-allow/verification/evidence-cycle-1.md"
    ).read_text(encoding="utf-8")


@pytest.mark.unit
def test_verify_allow_empty_records_no_change_evidence(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _run([str(WORKTREE_SH), "create", "empty-allowed"], cwd=repo)
    _mark_dispatch_complete(repo, "empty-allowed")

    result = _run(
        [str(VERIFY_SH), "--slug", "empty-allowed", "--allow-empty"],
        cwd=repo,
    )

    assert result.returncode == 0, result.stderr
    assert "- None" in Path(result.stdout.strip()).read_text(encoding="utf-8")


@pytest.mark.unit
def test_verify_runs_all_checks_after_one_fails(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "all-checks"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    _mark_dispatch_complete(repo, "all-checks")

    result = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "all-checks",
            "--check",
            "exit 3",
            "--check",
            "echo second-check",
            "--allow-worker-code-execution",
        ],
        cwd=repo,
    )

    assert result.returncode != 0
    verification = repo / ".agents/grok/all-checks/verification"
    assert "second-check" in (verification / "check-1-2.log").read_text(
        encoding="utf-8"
    )


@pytest.mark.unit
def test_verify_preserves_separate_remediation_cycle_artifacts(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "cycle-artifacts"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("cycle one\n")
    _mark_dispatch_complete(repo, "cycle-artifacts", cycle=1)

    first = _run([str(VERIFY_SH), "--slug", "cycle-artifacts"], cwd=repo)
    assert first.returncode == 0, first.stderr

    (worktree / "net.py").write_text("cycle two\n")
    _mark_dispatch_complete(repo, "cycle-artifacts", cycle=2)
    second = _run([str(VERIFY_SH), "--slug", "cycle-artifacts"], cwd=repo)

    assert second.returncode == 0, second.stderr
    verification = repo / ".agents/grok/cycle-artifacts/verification"
    assert (verification / "evidence-cycle-1.md").is_file()
    assert (verification / "diff-cycle-1.patch").is_file()
    assert (verification / "changed-files-cycle-1.txt").is_file()
    assert (verification / "evidence-cycle-2.md").is_file()
    assert (verification / "diff-cycle-2.patch").is_file()
    assert (verification / "changed-files-cycle-2.txt").is_file()


@pytest.mark.unit
def test_verify_binary_patch_contains_replayable_payload(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "binary"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "blob.bin").write_bytes(b"\x00\x01\x02\xff")
    _mark_dispatch_complete(repo, "binary")

    result = _run(
        [str(VERIFY_SH), "--slug", "binary", "--allow", "blob.bin"],
        cwd=repo,
    )

    assert result.returncode == 0, result.stderr
    patch = repo / ".agents/grok/binary/verification/diff-cycle-1.patch"
    assert "GIT binary patch" in patch.read_text(encoding="utf-8")


@pytest.mark.unit
def test_verify_skips_checks_when_precheck_scope_fails(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "scope-before-check"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    (worktree / "outside.py").write_text("outside\n")
    _mark_dispatch_complete(repo, "scope-before-check")

    result = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "scope-before-check",
            "--allow",
            "net.py",
            "--check",
            "printf ran > marker.txt",
            "--allow-worker-code-execution",
        ],
        cwd=repo,
    )

    assert result.returncode != 0
    assert not (worktree / "marker.txt").exists()
    report = repo / ".agents/grok/scope-before-check/verification/evidence-cycle-1.md"
    assert "checks skipped" in report.read_text(encoding="utf-8").lower()


@pytest.mark.unit
@pytest.mark.parametrize(
    ("command", "expected"),
    [
        ("git add net.py", "No staged file content: FAIL"),
        ("git add net.py && git commit -qm check-commit", "HEAD unchanged: FAIL"),
    ],
)
def test_verify_rejects_integrity_changes_made_by_check(
    tmp_path: Path, command: str, expected: str
) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "check-mutates-git"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    _mark_dispatch_complete(repo, "check-mutates-git")

    result = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "check-mutates-git",
            "--allow",
            "net.py",
            "--check",
            command,
            "--allow-worker-code-execution",
        ],
        cwd=repo,
    )

    assert result.returncode != 0
    report = repo / ".agents/grok/check-mutates-git/verification/evidence-cycle-1.md"
    assert expected in report.read_text(encoding="utf-8")


@pytest.mark.unit
def test_verify_recaptures_scope_after_check_creates_file(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    out = _run([str(WORKTREE_SH), "create", "check-adds-file"], cwd=repo)
    worktree = Path(out.stdout.strip())
    (worktree / "net.py").write_text("changed\n")
    _mark_dispatch_complete(repo, "check-adds-file")

    result = _run(
        [
            str(VERIFY_SH),
            "--slug",
            "check-adds-file",
            "--allow",
            "net.py",
            "--check",
            "printf generated > outside.txt",
            "--allow-worker-code-execution",
        ],
        cwd=repo,
    )

    assert result.returncode != 0
    report = repo / ".agents/grok/check-adds-file/verification/evidence-cycle-1.md"
    content = report.read_text(encoding="utf-8")
    assert "Final scope: FAIL" in content
    assert "Out of scope: `outside.txt`" in content


@pytest.mark.unit
def test_scripts_are_executable_and_syntactically_valid() -> None:
    for script in (COMMON_SH, WORKTREE_SH, DISPATCH_SH, VERIFY_SH):
        assert script.exists(), script
        check = subprocess.run(
            ["bash", "-n", str(script)],
            text=True,
            capture_output=True,
            check=False,
        )
        assert check.returncode == 0, f"{script.name}: {check.stderr}"

    for script in (WORKTREE_SH, DISPATCH_SH, VERIFY_SH):
        assert script.stat().st_mode & stat.S_IXUSR, f"{script.name} is not executable"
