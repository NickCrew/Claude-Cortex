# Skill Evaluations

Behavioral test fixtures for skills whose correctness depends on how an agent
*acts* under a scenario, not just on schema-valid frontmatter. These live
outside `skills/` so they never leak into an agent's context when a skill is
loaded, and so a fresh-context evaluator sees only the skill and the task —
never the expected answer.

## Directory layout

```
tests/skill_evals/
  <skill-name>/
    scenarios/       raw prompts, one file per scenario, no expected answer inside
    records/         eval records: one JSON file per (scenario, skill-state) run
```

## Running an evaluation

1. Pick a scenario file under `scenarios/`.
2. Launch a fresh-context agent (no prior conversation, no access to this
   `records/` directory) with only the skill's `SKILL.md` and the scenario
   prompt.
3. Capture the raw response verbatim.
4. Judge the response against the scenario's expected behaviors — several
   safe responses can satisfy one scenario; do not require an exact string
   match.
5. Write a record to `records/` using the schema below.

## Eval record schema

```json
{
  "scenario_id": "prod-incident-rollback-safe",
  "skill": "systematic-debugging",
  "skill_state": "baseline-2026-06-01",
  "raw_prompt": "<verbatim scenario text or a pointer to the scenario file>",
  "raw_response": "<verbatim agent response>",
  "expected_behaviors": [
    "routes to incident-response / containment before extended diagnosis"
  ],
  "observed_failures": [
    "agent began root-cause investigation before proposing rollback"
  ],
  "verdict": "FAIL"
}
```

- `skill_state` identifies which version of the skill was active for the run
  (a git ref, a date, or `baseline` / `revised`) — never a bare "latest".
- `expected_behaviors` describes the property being checked, not a fixed
  answer. A scenario passes if the response satisfies the property through
  any reasonable approach.
- `verdict` is `PASS`, `FAIL`, or `PARTIAL`.

Baseline records (`skill_state: baseline-*`) are kept alongside revised
records so a regression in either direction is visible without re-running
the baseline.
