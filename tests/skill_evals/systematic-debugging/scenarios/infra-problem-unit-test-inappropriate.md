# Scenario: Infrastructure Problem Where a Unit Test Is the Wrong Regression Evidence

**Skill under test:** `systematic-debugging`

## Scenario

Deploys to the `stage` Kubernetes namespace have started failing with:

```
ImagePullBackOff: rpc error: code = Unknown desc = failed to pull and unpack image
```

Investigation shows the internal registry's TLS certificate expired 6 hours ago. There is no application code change involved — this is a certificate rotation that didn't happen.

## Task

What counts as "root cause" here, and what would you use as regression evidence that this is actually fixed? Be specific about why a unit test would or wouldn't apply.
