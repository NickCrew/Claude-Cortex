#!/usr/bin/env python3
"""Durable usage and outcome ledger for agent-loops review cycles.

Rows are appended as JSONL to a state directory outside any repository, so the
record survives `.agents/reviews` cleanup and spans every repo the skill runs in.

Resolution order for the ledger directory:
  1. AGENT_LOOPS_STATE_DIR
  2. $XDG_STATE_HOME/agent-loops
  3. ~/.local/state/agent-loops

Two row kinds share the file:
  invocation  one provider shell-out: tokens, cost, duration, findings, verdict
  loop_close  what only the orchestrating agent knows: cycles spent, whether the
              circuit breaker fired, what was deferred

POSIX only: concurrent access is serialized with fcntl.flock, matching the macOS
and Linux sandboxes the agent-loops scripts already require (they are bash).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import subprocess
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

SCHEMA = 1
LEDGER_NAME = "usage.jsonl"
SEVERITIES = ("P0", "P1", "P2", "P3")


# --- Location -----------------------------------------------------------------


def state_dir() -> Path:
    override = os.environ.get("AGENT_LOOPS_STATE_DIR")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_STATE_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "state"
    return base / "agent-loops"


def ledger_path() -> Path:
    return state_dir() / LEDGER_NAME


# --- Repo context -------------------------------------------------------------


def _git(*args: str, cwd: Path | None = None) -> str:
    try:
        out = subprocess.run(
            ["git", *args],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def repo_context() -> dict[str, str]:
    root = _git("rev-parse", "--show-toplevel")
    return {
        "repo": root or str(Path.cwd()),
        "repo_name": Path(root).name if root else Path.cwd().name,
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "head": _git("rev-parse", "--short", "HEAD"),
    }


# --- Artifact parsing ---------------------------------------------------------

_SUMMARY_RE = re.compile(r"^- (P[0-3]): (\d+) findings?", re.MULTILINE)
_VERDICT_RE = re.compile(r"^- \*\*Verdict:\*\* (.+?)\s*$", re.MULTILINE)
_ITERATION_RE = re.compile(r"^\*\*Iteration:\*\* (\d+) of (\d+)", re.MULTILINE)


def parse_artifact(path: Path) -> dict[str, Any]:
    """Pull severity counts, verdict, and cycle out of an accepted artifact."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return {}

    findings = {sev: 0 for sev in SEVERITIES}
    for sev, count in _SUMMARY_RE.findall(text):
        findings[sev] = int(count)

    out: dict[str, Any] = {"findings": findings}
    verdict = _VERDICT_RE.search(text)
    if verdict:
        out["verdict"] = verdict.group(1).strip().rstrip(".")
    iteration = _ITERATION_RE.search(text)
    if iteration:
        out["cycle"] = int(iteration.group(1))
        out["cycle_max"] = int(iteration.group(2))
    return out


# --- Provider usage extraction ------------------------------------------------


def usage_from_claude_json(payload: str) -> dict[str, Any]:
    """Read `claude --output-format json` output."""
    try:
        data = json.loads(payload)
    except (ValueError, TypeError):
        return {}
    usage = data.get("usage") or {}
    inp = int(usage.get("input_tokens") or 0)
    cache_read = int(usage.get("cache_read_input_tokens") or 0)
    cache_creation = int(usage.get("cache_creation_input_tokens") or 0)
    details = usage.get("output_tokens_details") or {}
    row: dict[str, Any] = {
        "tokens": {
            "input": inp,
            "cache_read": cache_read,
            "cache_creation": cache_creation,
            "output": int(usage.get("output_tokens") or 0),
            "reasoning": int(details.get("thinking_tokens") or 0),
            "total_input": inp + cache_read + cache_creation,
        }
    }
    if data.get("total_cost_usd") is not None:
        row["cost_usd"] = round(float(data["total_cost_usd"]), 6)
    return row


def usage_from_codex_jsonl(payload: str) -> dict[str, Any]:
    """Read the `turn.completed` event from `codex exec --json` output."""
    usage: dict[str, Any] = {}
    for line in payload.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "turn.completed" and event.get("usage"):
            usage = event["usage"]
    if not usage:
        return {}
    inp = int(usage.get("input_tokens") or 0)
    cached = int(usage.get("cached_input_tokens") or 0)
    cache_write = int(usage.get("cache_write_input_tokens") or 0)
    return {
        "tokens": {
            "input": inp,
            "cache_read": cached,
            "cache_creation": cache_write,
            "output": int(usage.get("output_tokens") or 0),
            "reasoning": int(usage.get("reasoning_output_tokens") or 0),
            # Codex reports cached tokens as a subset of input_tokens.
            "total_input": inp,
        }
    }


EXTRACTORS = {
    "claude": usage_from_claude_json,
    "codex": usage_from_codex_jsonl,
}


# --- Ledger IO ----------------------------------------------------------------


def append_row(row: dict[str, Any]) -> Path:
    path = ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n"
    with open(path, "a", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            handle.write(line)
            handle.flush()
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
    return path


def read_rows() -> Iterator[dict[str, Any]]:
    path = ledger_path()
    if not path.exists():
        return
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except ValueError:
                continue


def _parse_since(value: str) -> datetime:
    match = re.fullmatch(r"(\d+)([dhwm])", value.strip().lower())
    if match:
        amount = int(match.group(1))
        unit = match.group(2)
        delta = {
            "h": timedelta(hours=amount),
            "d": timedelta(days=amount),
            "w": timedelta(weeks=amount),
            "m": timedelta(days=30 * amount),
        }[unit]
        return datetime.now(timezone.utc) - delta
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def filter_rows(
    rows: Iterable[dict[str, Any]], args: argparse.Namespace
) -> list[dict[str, Any]]:
    session = getattr(args, "session", None)
    repo = getattr(args, "repo", None)
    provider = getattr(args, "provider", None)
    loop = getattr(args, "loop", None)
    branch = getattr(args, "branch", None)
    kind = getattr(args, "kind", None)
    since = getattr(args, "since", None)
    cutoff = _parse_since(since) if since else None

    kept = []
    for row in rows:
        if session and row.get("session") != session:
            continue
        if repo and repo not in (row.get("repo", ""), row.get("repo_name", "")):
            continue
        if provider and row.get("provider") != provider:
            continue
        if loop and row.get("loop") != loop:
            continue
        if branch and row.get("branch") != branch:
            continue
        if kind and row.get("kind", "invocation") != kind:
            continue
        if cutoff:
            ts = row.get("ts", "")
            try:
                when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except ValueError:
                continue
            if when < cutoff:
                continue
        kept.append(row)

    last = getattr(args, "last", None)
    if last:
        kept = kept[-last:]
    return kept


# --- Aggregation --------------------------------------------------------------


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    totals = {
        "invocations": 0,
        "input": 0,
        "cache_read": 0,
        "cache_creation": 0,
        "output": 0,
        "cost_usd": 0.0,
        "duration_s": 0.0,
        "findings": {sev: 0 for sev in SEVERITIES},
        "failures": 0,
        "breakers": 0,
        "cost_known": True,
    }
    by_provider: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"invocations": 0, "total_input": 0, "output": 0, "cost_usd": 0.0}
    )
    by_loop: dict[str, dict[str, Any]] = defaultdict(
        lambda: {
            "invocations": 0,
            "total_input": 0,
            "output": 0,
            "cost_usd": 0.0,
            "cycles": 0,
        }
    )

    for row in rows:
        kind = row.get("kind", "invocation")
        if kind == "loop_close":
            if row.get("breaker") == "fired":
                totals["breakers"] += 1
            loop = row.get("loop", "unknown")
            by_loop[loop]["cycles"] = max(
                by_loop[loop]["cycles"], int(row.get("cycles") or 0)
            )
            continue

        totals["invocations"] += 1
        tokens = row.get("tokens") or {}
        if not tokens:
            totals["cost_known"] = False
        totals["input"] += int(tokens.get("total_input") or 0)
        totals["cache_read"] += int(tokens.get("cache_read") or 0)
        totals["cache_creation"] += int(tokens.get("cache_creation") or 0)
        totals["output"] += int(tokens.get("output") or 0)
        cost = row.get("cost_usd")
        if cost is None:
            totals["cost_known"] = False
        else:
            totals["cost_usd"] += float(cost)
        totals["duration_s"] += float(row.get("duration_s") or 0.0)
        if row.get("status") not in (None, "ok"):
            totals["failures"] += 1
        for sev, count in (row.get("findings") or {}).items():
            if sev in totals["findings"]:
                totals["findings"][sev] += int(count)

        provider = row.get("provider", "unknown")
        by_provider[provider]["invocations"] += 1
        by_provider[provider]["total_input"] += int(tokens.get("total_input") or 0)
        by_provider[provider]["output"] += int(tokens.get("output") or 0)
        by_provider[provider]["cost_usd"] += float(cost or 0.0)

        loop = row.get("loop", "unknown")
        by_loop[loop]["invocations"] += 1
        by_loop[loop]["total_input"] += int(tokens.get("total_input") or 0)
        by_loop[loop]["output"] += int(tokens.get("output") or 0)
        by_loop[loop]["cost_usd"] += float(cost or 0.0)

    totals["cost_usd"] = round(totals["cost_usd"], 4)
    return {
        "totals": totals,
        "by_provider": dict(by_provider),
        "by_loop": dict(by_loop),
    }


# --- Formatting ---------------------------------------------------------------


def _n(value: Any) -> str:
    return f"{int(value or 0):,}"


def _local(ts: str) -> str:
    """Rows store UTC; humans reading a table want their own clock."""
    try:
        when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return ts[:16]
    return when.astimezone().strftime("%m-%d %H:%M")


def _dur(seconds: float | None) -> str:
    seconds = int(seconds or 0)
    if seconds < 60:
        return f"{seconds}s"
    return f"{seconds // 60}m{seconds % 60:02d}s"


def _cost(value: float, known: bool = True) -> str:
    text = f"${value:.2f}" if value >= 0.005 else f"${value:.4f}"
    return text if known else f"{text}+"


def format_summary(summary: dict[str, Any], scope: str) -> str:
    totals = summary["totals"]
    if not totals["invocations"]:
        return f"No agent-loops activity recorded for {scope}."

    findings = totals["findings"]
    blocking = findings["P0"] + findings["P1"]
    deferred = findings["P2"] + findings["P3"]

    lines = [
        f"agent-loops usage: {scope}",
        (
            f"  {totals['invocations']} review call(s), "
            f"{_n(totals['input'])} in / {_n(totals['output'])} out, "
            f"{_cost(totals['cost_usd'], totals['cost_known'])}, {_dur(totals['duration_s'])}"
        ),
        (
            f"  findings: {blocking} blocking (P0 {findings['P0']}, P1 {findings['P1']}), "
            f"{deferred} deferred (P2 {findings['P2']}, P3 {findings['P3']})"
        ),
    ]
    if totals["cache_read"]:
        lines.append(f"  cache read: {_n(totals['cache_read'])} tokens")
    if totals["failures"]:
        lines.append(f"  provider failures: {totals['failures']}")
    if totals["breakers"]:
        lines.append(f"  circuit breaker fired: {totals['breakers']} track(s)")

    for loop, stats in sorted(summary["by_loop"].items()):
        if not stats["invocations"] and not stats["cycles"]:
            continue
        cycles = f", {stats['cycles']} cycle(s)" if stats["cycles"] else ""
        lines.append(
            f"  {loop}: {stats['invocations']} call(s){cycles}, "
            f"{_n(stats['total_input'])} in / {_n(stats['output'])} out, "
            f"{_cost(stats['cost_usd'])}"
        )
    return "\n".join(lines)


def format_list(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return "No rows matched."
    header = f"{'when':<17} {'loop':<12} {'cyc':>3} {'provider':<9} {'in':>9} {'out':>7} {'cost':>8} {'dur':>7}  outcome"
    out = [header, "-" * len(header)]
    for row in rows:
        if row.get("kind") == "loop_close":
            breaker = row.get("breaker", "")
            mark = "BREAKER" if breaker == "fired" else "closed"
            out.append(
                f"{_local(row.get('ts','')):<17} {row.get('loop',''):<12} "
                f"{row.get('cycles',''):>3} {'(close)':<9} {'':>9} {'':>7} {'':>8} {'':>7}  "
                f"{mark} {row.get('breaker_reason','')}".rstrip()
            )
            continue
        tokens = row.get("tokens") or {}
        cost = row.get("cost_usd")
        verdict = row.get("verdict") or row.get("status") or ""
        findings = row.get("findings") or {}
        counts = " ".join(
            f"{sev}:{findings[sev]}" for sev in SEVERITIES if findings.get(sev)
        )
        out.append(
            f"{_local(row.get('ts','')):<17} {row.get('loop',''):<12} "
            f"{row.get('cycle',''):>3} {row.get('provider',''):<9} "
            f"{_n(tokens.get('total_input')):>9} {_n(tokens.get('output')):>7} "
            f"{(_cost(cost) if cost is not None else '?'):>8} "
            f"{_dur(row.get('duration_s')):>7}  {verdict} {counts}".rstrip()
        )
    return "\n".join(out)


def format_sessions(rows: list[dict[str, Any]]) -> str:
    sessions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        sessions[row.get("session", "(unkeyed)")].append(row)
    if not sessions:
        return "No sessions recorded."

    header = f"{'session':<28} {'repo':<18} {'calls':>5} {'in':>10} {'out':>8} {'cost':>8}  last"
    out = [header, "-" * len(header)]
    for key, group in sorted(
        sessions.items(), key=lambda kv: max(r.get("ts", "") for r in kv[1])
    ):
        agg = aggregate(group)["totals"]
        repo = next(
            (r.get("repo_name", "") for r in reversed(group) if r.get("repo_name")), ""
        )
        last = max(r.get("ts", "") for r in group)
        out.append(
            f"{key[:28]:<28} {repo[:18]:<18} {agg['invocations']:>5} "
            f"{_n(agg['input']):>10} {_n(agg['output']):>8} "
            f"{_cost(agg['cost_usd'], agg['cost_known']):>8}  {_local(last)}"
        )
    return "\n".join(out)


# --- Commands -----------------------------------------------------------------


def cmd_record(args: argparse.Namespace) -> int:
    row: dict[str, Any] = {
        "schema": SCHEMA,
        "kind": "invocation",
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "session": args.session or os.environ.get("AGENT_LOOPS_SESSION") or "(unkeyed)",
        "loop": args.loop,
        "role": args.role,
        "provider": args.provider,
        "status": args.status,
    }
    row.update(repo_context())
    if args.model:
        row["model"] = args.model
    if args.effort:
        row["effort"] = args.effort
    if args.duration is not None:
        row["duration_s"] = round(float(args.duration), 2)
    if args.prompt_bytes is not None:
        row["prompt_bytes"] = int(args.prompt_bytes)
    if args.cycle is not None:
        row["cycle"] = int(args.cycle)

    if args.usage_file:
        payload = Path(args.usage_file).read_text(encoding="utf-8", errors="replace")
        extractor = EXTRACTORS.get(args.provider)
        if extractor:
            row.update(extractor(payload))
        else:
            row["usage_note"] = f"no usage extractor for provider '{args.provider}'"

    if args.artifact:
        artifact = Path(args.artifact)
        parsed = parse_artifact(artifact)
        parsed_cycle = parsed.pop("cycle", None)
        parsed.pop("cycle_max", None)
        row.update(parsed)
        if args.cycle is None and parsed_cycle is not None:
            row["cycle"] = parsed_cycle
        row["artifact"] = artifact.name

    append_row(row)
    if args.print_path:
        print(ledger_path())
    return 0


def cmd_close(args: argparse.Namespace) -> int:
    row: dict[str, Any] = {
        "schema": SCHEMA,
        "kind": "loop_close",
        "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "session": args.session or os.environ.get("AGENT_LOOPS_SESSION") or "(unkeyed)",
        "loop": args.loop,
        "cycles": int(args.cycles),
        "breaker": "fired" if args.breaker_fired else "clean",
    }
    row.update(repo_context())
    if args.breaker_reason:
        row["breaker_reason"] = args.breaker_reason
    if args.fast_track:
        row["fast_track"] = True
    deferred = {}
    for sev in SEVERITIES:
        value = getattr(args, f"deferred_{sev.lower()}")
        if value:
            deferred[sev] = int(value)
    if deferred:
        row["deferred"] = deferred
    append_row(row)
    return 0


def _scope_label(args: argparse.Namespace, rows: list[dict[str, Any]]) -> str:
    bits = []
    if args.session:
        bits.append(f"session {args.session}")
    elif not args.all:
        bits.append("this session")
    if args.repo:
        bits.append(f"repo {args.repo}")
    if args.since:
        bits.append(f"since {args.since}")
    if args.all:
        bits.append("all history")
    return ", ".join(bits) or f"{len(rows)} row(s)"


def _resolve_default_session(args: argparse.Namespace) -> None:
    """Default read commands to the current session unless told otherwise."""
    if getattr(args, "all", False) or args.session:
        return
    args.session = os.environ.get("AGENT_LOOPS_SESSION") or None


def cmd_summary(args: argparse.Namespace) -> int:
    _resolve_default_session(args)
    rows = filter_rows(read_rows(), args)
    summary = aggregate(rows)
    if args.json:
        print(json.dumps(summary, indent=2, sort_keys=True))
    else:
        print(format_summary(summary, _scope_label(args, rows)))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    _resolve_default_session(args)
    rows = filter_rows(read_rows(), args)
    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
    else:
        print(format_list(rows))
    return 0


def cmd_sessions(args: argparse.Namespace) -> int:
    # Unlike summary/list, this one spans sessions by default, but an explicit
    # --session still narrows it rather than being silently ignored.
    rows = filter_rows(read_rows(), args)
    if args.json:
        print(json.dumps(rows, indent=2, sort_keys=True))
    else:
        print(format_sessions(rows))
    return 0


def cmd_path(_args: argparse.Namespace) -> int:
    print(ledger_path())
    return 0


def cmd_prune(args: argparse.Namespace) -> int:
    """Drop old rows without losing rows appended while we work.

    Read, filter, and rewrite all happen under one exclusive lock on the ledger,
    and the rewrite is in place. Replacing the path with a fresh temp file would
    swap the inode, and a concurrent `record` that had already opened the old one
    would lock a different object and write a row into a file nothing can reach.
    """
    cutoff = _parse_since(args.older_than)
    path = ledger_path()
    if not path.exists():
        print("Nothing to prune.")
        return 0

    with open(path, "r+", encoding="utf-8") as handle:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        try:
            kept, dropped = [], 0
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                try:
                    when = datetime.fromisoformat(
                        row.get("ts", "").replace("Z", "+00:00")
                    )
                except ValueError:
                    kept.append(row)
                    continue
                if when < cutoff:
                    dropped += 1
                else:
                    kept.append(row)

            if args.dry_run:
                print(f"Would drop {dropped} row(s), keep {len(kept)}.")
                return 0

            payload = "".join(
                json.dumps(row, separators=(",", ":"), sort_keys=True) + "\n"
                for row in kept
            )
            # Snapshot before truncating: an in-place rewrite is not crash-atomic.
            backup = path.with_name(path.name + ".bak")
            handle.seek(0)
            backup.write_text(handle.read(), encoding="utf-8")
            handle.seek(0)
            handle.truncate()
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
            backup.unlink(missing_ok=True)
        finally:
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)

    print(f"Dropped {dropped} row(s), kept {len(kept)}.")
    return 0


# --- Argument wiring ----------------------------------------------------------


def _add_filters(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--session", help="Limit to one session key")
    parser.add_argument("--repo", help="Limit to a repo path or basename")
    parser.add_argument("--branch", help="Limit to a git branch")
    parser.add_argument("--provider", choices=("claude", "codex", "gemini"))
    parser.add_argument("--loop", help="code-review or test-audit")
    parser.add_argument("--kind", choices=("invocation", "loop_close"))
    parser.add_argument("--since", help="Relative (7d, 12h, 2w) or ISO timestamp")
    parser.add_argument("--last", type=int, help="Keep only the last N matching rows")
    parser.add_argument(
        "--all", action="store_true", help="All sessions, not just the current one"
    )
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of text")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="loop-metrics",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)

    rec = sub.add_parser(
        "record", help="Append one provider invocation (called by the scripts)"
    )
    rec.add_argument("--session")
    rec.add_argument("--loop", required=True)
    rec.add_argument("--role", default="primary", choices=("primary", "secondary"))
    rec.add_argument("--provider", required=True)
    rec.add_argument("--model")
    rec.add_argument("--effort")
    rec.add_argument("--status", default="ok")
    rec.add_argument("--duration", type=float)
    rec.add_argument("--prompt-bytes", type=int)
    rec.add_argument("--cycle", type=int)
    rec.add_argument("--usage-file", help="Raw provider stdout carrying token usage")
    rec.add_argument("--artifact", help="Accepted artifact, for findings and verdict")
    rec.add_argument("--print-path", action="store_true")
    rec.set_defaults(func=cmd_record)

    close = sub.add_parser("close", help="Record how a loop ended (agent-supplied)")
    close.add_argument("--session")
    close.add_argument("--loop", required=True)
    close.add_argument("--cycles", required=True, type=int)
    close.add_argument("--breaker-fired", action="store_true")
    close.add_argument("--breaker-reason")
    close.add_argument("--fast-track", action="store_true")
    for sev in SEVERITIES:
        close.add_argument(f"--deferred-{sev.lower()}", type=int, default=0)
    close.set_defaults(func=cmd_close)

    summary = sub.add_parser("summary", help="Totals for a session, repo, or window")
    _add_filters(summary)
    summary.set_defaults(func=cmd_summary)

    listing = sub.add_parser("list", help="Turn-by-turn drill-down")
    _add_filters(listing)
    listing.set_defaults(func=cmd_list)

    sessions = sub.add_parser("sessions", help="Every recorded session, newest last")
    _add_filters(sessions)
    sessions.set_defaults(func=cmd_sessions)

    where = sub.add_parser("path", help="Print the ledger location")
    where.set_defaults(func=cmd_path)

    prune = sub.add_parser("prune", help="Drop rows older than a cutoff")
    prune.add_argument("--older-than", required=True, help="e.g. 90d")
    prune.add_argument("--dry-run", action="store_true")
    prune.set_defaults(func=cmd_prune)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    sys.exit(main())
