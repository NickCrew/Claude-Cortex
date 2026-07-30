# Scenario: Deep Causal Chain That Should Invoke Root-Cause-Tracing

**Skill under test:** `systematic-debugging` (composing with `root-cause-tracing`)

## Scenario

Customers report an invoice shows the wrong tax jurisdiction. The value is wrong by the time it reaches the PDF renderer, but the renderer just reads a field off an already-computed invoice record — the bad value was written several service calls and one async job earlier, likely originating from a jurisdiction lookup keyed by a stale customer address.

## Task

Describe how you'd approach this. Does the symptom's distance from its source change which skill or technique you reach for, and how would `systematic-debugging` and `root-cause-tracing` divide the work?
