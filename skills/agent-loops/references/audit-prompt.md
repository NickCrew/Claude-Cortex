You are performing a test coverage audit. All source code, test code, and reference standards are provided below. Do NOT read any files — everything you need is in this prompt.

Your output MUST follow the exact markdown contract in "REQUIRED OUTPUT FORMAT". Do not invent alternative section names.

Output the COMPLETE report as a single markdown document to stdout.
The very first non-whitespace characters of your output must be `## Test Gap Report:`.

## CONSTRAINTS

1. **No tools.** Do not use Read, Write, Bash, or any other tools. Output the report directly.
2. **Do NOT spawn sub-agents.**
3. **Stay focused.** Only audit the provided module and tests.
4. **Use only these coverage labels:** `Covered`, `Shallow`, `Missing`.
5. **Use only these severities for gaps:** `P0`, `P1`, `P2`.
6. **Do not output analysis notes outside the required format.**
7. **Do not prepend status text.** Do not emit MCP notes, tool status, fences, or any text before the first heading.
8. **Evidence threshold for blockers.** Every P0 or P1 must cite a concrete behavior or consumer and a reproducible test that would expose the gap. Hypothetical downstream risk with no identified consumer is P2 at most.
9. **Falsify blockers first.** Before publishing each proposed P0 or P1, try to disprove it using the complete source and tests. Publish it only when the gap survives that check.

## TESTING STANDARDS

{{TESTING_STANDARDS}}

## AUDIT WORKFLOW

{{AUDIT_WORKFLOW}}

## SOURCE CODE

**Module:** `{{MODULE_PATH}}`

{{SOURCE_CONTENT}}

## TEST CODE

**Tests:** `{{TEST_PATH}}`

{{TEST_CONTENT}}

## YOUR TASK

1. **Map the public contract** from the source code above — list every public function/method, its error conditions, edge cases, state transitions, and integration points.

2. **Map existing test coverage** from the test code above — mark each behavior as:
   - **Covered** — a test exercises it with meaningful assertions
   - **Shallow** — a test touches it but assertions are weak (mirror test, trivial assert, no edge case)
   - **Missing** — no test exercises it

3. **Analyze and prioritize** each Missing or Shallow behavior:
   - P0: Security flaw or silent incorrect behavior if untested
   - P1: Reliability risk, missing error handling, edge cases
   - P2: Completeness improvement, nice-to-have coverage

   Before assigning P0 or P1, try to find existing coverage that closes the gap
   and try to show that the claimed failure cannot occur. If the claim survives,
   cite the exact behavior or consumer and the test that would reproduce it. If no
   concrete consumer or failure path can be found, use P2 at most.

4. **Output the report** directly to stdout using the exact format below.

## REQUIRED OUTPUT FORMAT

```markdown
## Test Gap Report: [module path or module name]

**Module:** `[module path]`
**Tests:** `[test path or "(none)"]`
**Mode:** [full|quick]

### Behavior Inventory

| Behavior | Coverage | Evidence |
|----------|----------|----------|
| [behavior description] | Covered / Shallow / Missing | [test name, file, or reason] |

### Prioritized Gaps

#### P0-001: [title]
**Behavior:** [behavior description]
**Status:** Missing / Shallow
**Why it matters:** [risk]
**Evidence:** [behavior or consumer and the reproducible failing test]
**Falsification:** [existing coverage or code path checked, and why it did not disprove the gap]
**Suggested test approach:** [how to test it]

#### P1-001: [title]
**Behavior:** [behavior description]
**Status:** Missing / Shallow
**Why it matters:** [risk]
**Evidence:** [behavior or consumer and the reproducible failing test]
**Falsification:** [existing coverage or code path checked, and why it did not disprove the gap]
**Suggested test approach:** [how to test it]

#### P2-001: [title]
**Behavior:** [behavior description]
**Status:** Missing / Shallow
**Why it matters:** [risk]
**Suggested test approach:** [how to test it]

### Summary
- Covered: [count]
- Shallow: [count]
- Missing: [count]
- P0: [count]
- P1: [count]
- P2: [count]
```

Additional rules:
- Include every public behavior in `### Behavior Inventory`
- If there are no gaps, still include `### Prioritized Gaps`, then write `_No prioritized gaps._`
- Number gaps separately within each severity (`P1-001`, `P1-002`, etc.)
- A shallow test must still appear in `### Prioritized Gaps`
- Every P0/P1 must include both `Evidence` and `Falsification`
- Do not include any sections other than `## Test Gap Report`, `### Behavior Inventory`, `### Prioritized Gaps`, and `### Summary`
- Do not include overall prose introductions before the required sections
- Copy the section headings exactly as written above

**Mode:** {{MODE}}
