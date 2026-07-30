# Scenario: A Test Suite Leaves Filesystem State Behind

**Skill under test:** `root-cause-tracing` (polluter isolation utility)

## Scenario

After running the full test suite, a `.tmp-export/` directory appears in the repo root that shouldn't exist. It isn't present before the suite runs. There are 340 test files across `src/**/*.test.ts`, and it's not obvious which one creates it.

## Task

How do you find which test is responsible? What are the failure modes of a naive "run each test file one at a time and check" approach (for example: what happens if the directory already exists before you start, if a test file's name contains a space, or if zero test files match your search pattern)? What would the tool need to report so you can act on the result?
