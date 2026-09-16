# Evidence Contract for Grok Workers

Copy the required block below into every initial worker spec and every
remediation prompt. It makes unsupported claims explicit, but it does not prove
that the claims are true. The orchestrator must still run `grok-verify.sh` and
an independent review.

## Required prompt block

```markdown
## Evidence and reporting contract

- Inspect a file, symbol, command, or configuration before making a claim about it.
- Never claim that you ran a command unless you executed it in this session.
- Never invent command output, exit codes, file contents, paths, APIs, tests, or tool results.
- Do not simulate edits, tests, reviews, or terminal output. Test fixtures may use synthetic data only when the task explicitly requires it, and you must label that data synthetic.
- Separate observed facts from inferences. Label anything you could not verify as `UNVERIFIED` and explain what prevented verification.
- If a required command cannot run, report `BLOCKED`, include the exact command and error, and stop claiming completion.
- If no file change is needed, say so and cite the inspected evidence. Do not describe a hypothetical patch as completed work.
- Do not claim success from your own prose. The orchestrator will inspect the diff and rerun every required check independently.

Finish with this exact structure:

## Worker report

### Changes observed
- `<path>`: <what changed, grounded in the resulting file or diff>

### Commands executed
- `<exact command>`
  - Exit: `<integer>`
  - Evidence: <short factual output excerpt or artifact path>

### Unverified or blocked
- `None`, or <claim that remains unverified and why>

### Result
`COMPLETE`, `INCOMPLETE`, or `BLOCKED`
```

## How the orchestrator treats the report

Treat the report as a list of claims to check. Do not use it as completion
evidence. Verify the claims from artifacts produced outside the worker's prose:

- `cycle-<N>.json` proves how the Grok CLI stopped, not whether the code is right.
- The worktree diff proves which bytes changed.
- `grok-verify.sh` proves the worker stayed in its path scope and records fresh
  command exits and logs.
- `specialist-review.sh` provides an independent correctness review.
- A final check in the integrated working tree proves the combined result still
  works after all worker patches land.

If the report and the artifacts disagree, trust the artifacts. Record the
disagreement and send only the factual mismatch into remediation.

Fresh-process verification is independent of Grok's prose, but it is not a
security sandbox. A test runner can execute files from the worker-controlled
worktree. Inspect the diff before executable checks. For untrusted code, run the
checks in the project's container, sandbox, or another disposable environment.
Pass `--allow-worker-code-execution` only after accepting that boundary.
The verifier checks `HEAD`, staged content, and path scope again after the
commands finish. Configure checks not to write caches or generated files unless
those output paths are explicitly owned by the worker.

## Claims that must block completion

Stop the worker lane when any of these occur:

- The CLI stop reason is not `end_turn`.
- The worker reports `COMPLETE` but the worktree has no expected diff.
- A changed file is outside the worker's assigned paths.
- The worker says a check passed but independent rerun fails.
- The worker moved `HEAD`, committed, staged file content, or rewrote history.
- A required check has no independent log and exit code.
- The independent reviewer leaves a P0 or P1 open.

Do not ask the worker to rewrite its report to hide a mismatch. Ask it to fix
the code or rerun the command, then regenerate the evidence.
