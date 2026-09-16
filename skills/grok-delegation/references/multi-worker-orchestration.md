# Orchestrating One or More Grok Workers

Use one worker by default. Add workers only when the task splits into independent
lanes with disjoint file ownership. Parallel workers reduce elapsed time, but
they add an integration boundary that needs its own review and test pass.

## Build the worker plan

Write a small plan before creating any worktree:

| Worker | Slug | Depends on | Owned paths | Verification commands |
|---|---|---|---|---|
| A | `parser-errors` | none | `src/parser.py`, `tests/test_parser.py` | `pytest tests/test_parser.py -q` |
| B | `parser-docs` | none | `docs/parser.md` | `python scripts/check_docs.py docs/parser.md` |

Apply these rules:

- Give each worker one atomic change and one spec.
- Assign every writable path to exactly one active worker.
- Run workers in parallel only when they have no dependency and no overlapping
  file or generated-artifact ownership.
- Run dependent workers in sequence. Land and verify the dependency before
  creating the next worker from the new `HEAD`.
- Keep integration files, shared manifests, lock files, and generated indexes in
  one lane. Two workers must not race to update the same file.
- Record the common base SHA for every parallel lane.
- Give parallel documentation lanes the finalized behavior contract. Do not ask
  them to infer behavior from code another worker is still writing.

If ownership cannot be made disjoint, use one worker.

## Create and dispatch parallel lanes

Create one worktree and one state directory per slug from the same immutable base:

```bash
BASE_REF="$(git rev-parse HEAD)"
WT_A=$("$SKILL_DIR/scripts/grok-worktree.sh" create parser-errors --ref "$BASE_REF")
WT_B=$("$SKILL_DIR/scripts/grok-worktree.sh" create parser-docs --ref "$BASE_REF")
```

Write a separate spec for each lane. Include the evidence block from
`references/evidence-contract.md` in every spec.

Dispatch independent lanes in the background and keep separate logs:

```bash
"$SKILL_DIR/scripts/grok-dispatch.sh" \
  --slug parser-errors \
  --prompt-file .agents/grok/parser-errors/spec.md \
  >.agents/grok/parser-errors/dispatch.out \
  2>.agents/grok/parser-errors/dispatch.err &
PID_A=$!

"$SKILL_DIR/scripts/grok-dispatch.sh" \
  --slug parser-docs \
  --prompt-file .agents/grok/parser-docs/spec.md \
  >.agents/grok/parser-docs/dispatch.out \
  2>.agents/grok/parser-docs/dispatch.err &
PID_B=$!

wait "$PID_A"; EXIT_A=$?
wait "$PID_B"; EXIT_B=$?
```

Poll long runs often enough to keep the user informed. A nonzero lane exit stops
that lane. It does not invalidate successful sibling lanes.

## Verify each lane before review

Run verification with the lane's exact ownership and commands:

```bash
EVIDENCE_A=$("$SKILL_DIR/scripts/grok-verify.sh" \
  --slug parser-errors \
  --allow src/parser.py \
  --allow tests/test_parser.py \
  --check 'pytest tests/test_parser.py -q' \
  --allow-worker-code-execution)
```

Read the evidence artifact. Resolve scope violations and failing commands before
requesting review. Then run the independent source review and test audit from
inside that lane's worktree. Keep remediation within the same Grok session and
rerun verification after every remediation cycle.

The acknowledgement flag states that host checks may execute worker-authored
code. It provides no isolation. Inspect the lane diff first. Use the project's
sandbox or a disposable environment when the worker code is not trusted.

Do not let one Grok worker review another. Use the independent provider chain in
`agent-loops` for every lane.

## Land and integrate

Land only lanes with passing evidence and no open P0 or P1 findings. Use a stable
order, usually the worker plan order:

```bash
"$SKILL_DIR/scripts/grok-worktree.sh" land parser-errors --dry-run
"$SKILL_DIR/scripts/grok-worktree.sh" land parser-errors
"$SKILL_DIR/scripts/grok-worktree.sh" land parser-docs --dry-run
"$SKILL_DIR/scripts/grok-worktree.sh" land parser-docs
```

If a later patch no longer applies, stop. Do not hand-resolve a conflict while
still calling it that worker's verified output. Recreate or remediate the lane
against the integrated `HEAD`, then repeat its evidence and review gates.

After all lanes land:

1. Inspect the combined diff against the common base.
2. Run the project checks again in the integrated working tree.
3. Run one independent review over the combined source diff to catch interactions
   that no isolated lane could see.
4. Run the diff-scoped test audit required by `agent-loops`.
5. Apply the text gate to human-facing output.
6. Commit only after the integrated gates pass.

Isolated success is not integrated success. Report both states separately.

## Failure and circuit-breaker behavior

- Preserve a successful lane while remediating a failed sibling.
- Do not land partial output from a failed dispatch.
- Do not widen one worker's ownership during remediation without updating the
  plan and checking every sibling for overlap.
- Stop a lane after three review cycles with open P0 or P1 findings.
- Stop the whole integration when a required lane is blocked or when the combined
  review finds an unresolved P0 or P1.
- Report incomplete lanes and unverified checks directly. Never replace missing
  evidence with a worker's explanation.
