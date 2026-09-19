"""Command line entry points for offline harness qualification."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Sequence

from .calibration import validate_calibration_pair, verify_revision
from .events import EventStore, reconstruct_run
from .lifecycle import run_fake_lifecycle
from .manifests import load_and_verify_manifest
from .providers import qualify_adapter_records, replay_provider_record
from .scorer import score_run


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m claude_ctx_py.experiment")
    sub = parser.add_subparsers(dest="command", required=True)

    fake = sub.add_parser("fake-run", help="run the deterministic offline lifecycle")
    fake.add_argument("--state-dir", type=Path, required=True)
    fake.add_argument("--corpus", type=Path, required=True)
    fake.add_argument("--scorer", type=Path, required=True)
    fake.add_argument("--pricing", type=Path)
    fake.add_argument("--fake-provider", type=Path)
    fake.add_argument("--run-id", required=True)

    reconstruct = sub.add_parser("reconstruct", help="reconstruct a run from JSONL")
    reconstruct.add_argument("--events", type=Path, required=True)
    reconstruct.add_argument("--run-id", required=True)

    score = sub.add_parser("score", help="independently score a complete run")
    score.add_argument("--events", type=Path, required=True)
    score.add_argument("--run-id", required=True)
    score.add_argument("--scorer", type=Path, required=True)

    verify = sub.add_parser("verify-manifest", help="verify a frozen manifest")
    verify.add_argument("path", type=Path)

    calibration = sub.add_parser(
        "calibrate", help="replay the frozen local calibration controls"
    )
    calibration.add_argument("--repository", type=Path, required=True)
    calibration.add_argument("--state-dir", type=Path, required=True)
    calibration.add_argument("--corpus", type=Path, required=True)
    calibration.add_argument("--scorer", type=Path, required=True)
    calibration.add_argument(
        "--revision-source", choices=("accepted", "base"), required=True
    )
    calibration.add_argument("--task-id", action="append", default=[])

    replay = sub.add_parser(
        "replay-provider", help="normalize one immutable provider record offline"
    )
    replay.add_argument(
        "--provider", choices=("claude", "codex", "grok-cli"), required=True
    )
    replay.add_argument("--record", type=Path, required=True)
    replay.add_argument("--expected-sha256", required=True)

    adapters = sub.add_parser(
        "qualify-adapters", help="replay all frozen adapter contract fixtures"
    )
    adapters.add_argument("--qualification", type=Path, required=True)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "fake-run":
        result = run_fake_lifecycle(
            args.state_dir,
            args.corpus,
            args.scorer,
            run_id=args.run_id,
            pricing_manifest=args.pricing,
            fake_provider_executable=args.fake_provider,
        )
    elif args.command == "reconstruct":
        store = EventStore(args.events)
        result = reconstruct_run(store.events(args.run_id), args.run_id)
    elif args.command == "score":
        store = EventStore(args.events)
        run = reconstruct_run(store.events(args.run_id), args.run_id)
        result = score_run(run, load_and_verify_manifest(args.scorer))
    elif args.command == "verify-manifest":
        manifest = load_and_verify_manifest(args.path)
        result = {
            "manifest_type": manifest["manifest_type"],
            "version": manifest["version"],
            "content_sha256": manifest["content_sha256"],
            "valid": True,
        }
    elif args.command == "replay-provider":
        result = replay_provider_record(
            args.provider,
            args.record,
            expected_sha256=args.expected_sha256,
        )
    elif args.command == "qualify-adapters":
        qualification = load_and_verify_manifest(args.qualification)
        result = qualify_adapter_records(
            qualification, manifest_path=args.qualification.resolve()
        )
    else:
        corpus = load_and_verify_manifest(args.corpus)
        scorer = load_and_verify_manifest(args.scorer)
        validate_calibration_pair(corpus, scorer)
        selected = [
            task
            for task in corpus["tasks"]
            if not args.task_id or task["task_id"] in args.task_id
        ]
        if args.task_id and len(selected) != len(set(args.task_id)):
            raise ValueError("one or more requested task ids are not in the corpus")
        results = [
            verify_revision(
                args.repository.resolve(),
                task,
                args.corpus.resolve(),
                scorer,
                str(
                    scorer["task_contracts"][task["task_id"]]["accepted_result_ref"]
                    if args.revision_source == "accepted"
                    else task["base_sha"]
                ),
                args.state_dir.resolve(),
            )
            for task in selected
        ]
        expected = args.revision_source == "accepted"
        result = {
            "corpus_version": corpus["version"],
            "corpus_digest": corpus["content_sha256"],
            "scorer_version": scorer["version"],
            "scorer_digest": scorer["content_sha256"],
            "revision_source": args.revision_source,
            "expected_acceptable": expected,
            "controls_match_expectation": all(
                item["acceptable"] is expected for item in results
            ),
            "task_count": len(results),
            "results": results,
        }
    print(json.dumps(result, indent=2, sort_keys=True))
    if args.command == "calibrate" and not result["controls_match_expectation"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
