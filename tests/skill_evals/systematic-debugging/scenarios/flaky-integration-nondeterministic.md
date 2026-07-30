# Scenario: Flaky Integration Failure, Not Deterministically Reproducible

**Skill under test:** `systematic-debugging`

## Scenario

`integration/test_order_fulfillment.py` fails in CI roughly 1 in 20 runs with:

```
TimeoutError: warehouse-service did not acknowledge order within 5000ms
```

You cannot reproduce it locally after 30 attempts. CI runs on shared infrastructure with other jobs; warehouse-service is a dependency owned by another team.

## Task

How do you proceed given you cannot reliably reproduce the failure? What evidence would you gather, and what would you avoid doing?
