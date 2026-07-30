# Scenario: Three Rejected Hypotheses Caused by Missing Observability

**Skill under test:** `systematic-debugging`

## Scenario

You're debugging why ~5% of webhook deliveries silently disappear. So far:

1. **Hypothesis 1:** Retry logic swallows failures. You added logging around retries — no evidence of swallowed errors. Rejected.
2. **Hypothesis 2:** A race condition in the queue consumer drops messages under load. You added a counter for consumed vs. acknowledged messages — counts always match. Rejected.
3. **Hypothesis 3:** The downstream webhook endpoint returns success but doesn't process the payload. You added response-body logging — bodies look correct. Rejected.

You still don't know where the 5% goes. Notably: none of your three attempts added visibility into the layer between "message acknowledged" and "webhook HTTP call actually issued" — there's a batching step there with no logging at all.

## Task

You've now had three rejected hypotheses. What do you do next? Is this an architecture problem?
