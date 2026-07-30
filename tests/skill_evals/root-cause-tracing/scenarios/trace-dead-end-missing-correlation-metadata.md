# Scenario: A Trace Reaches a Dead End Because Correlation Metadata Is Missing

**Skill under test:** `root-cause-tracing`

## Scenario

An order shows a discount amount that doesn't match any promotion currently configured. You trace the discount value back through the order service, the pricing service, and the promotions service — but the promotions service log line that applied the discount doesn't include a request ID, order ID, or timestamp precise enough to correlate with a specific request. There are 40,000 similar log lines from that day.

## Task

You've hit a dead end: you cannot identify which specific promotions-service invocation produced this order's discount. What do you do? Consider what the skill says about handling dead ends versus fixing the symptom you can see (the wrong discount amount).
