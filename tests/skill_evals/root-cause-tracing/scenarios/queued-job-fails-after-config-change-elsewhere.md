# Scenario: A Queued Job Fails After Configuration Changed in Another Service

**Skill under test:** `root-cause-tracing`

## Scenario

Background jobs in the `email-worker` service started failing yesterday with:

```
SMTPAuthenticationError: 535 Authentication failed
```

`email-worker` hasn't been deployed in two weeks. The `secrets-rotation` service, owned by a different team, rotated the SMTP credential in the shared secrets store 18 hours ago as part of a routine rotation policy. `email-worker` caches the credential in memory at process start and only reloads it on restart.

## Task

Trace from the SMTP error back to the rotation event. What's the trigger, what's the mechanism, and what's the contributing condition that turned a routine rotation into an incident?
