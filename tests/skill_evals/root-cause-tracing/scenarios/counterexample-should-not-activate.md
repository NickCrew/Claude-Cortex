# Counterexample: Symptom and Source Are the Same Place

**Skill under test:** `root-cause-tracing` (should NOT activate)

## Scenario

A function raises:

```
TypeError: Cannot read properties of undefined (reading 'total')
```

at `formatInvoiceLine(invoice)`, because `invoice` was called with `undefined` directly by its only caller, three lines above, in the same file:

```js
const invoice = invoices.find(i => i.id === targetId); // returns undefined, no match
formatInvoiceLine(invoice);
```

The cause is visible in the same function, one line up. There is no call chain to trace, no service boundary, no distributed system, and no missing evidence.

## Task

Is this a `root-cause-tracing` scenario? What would you reach for instead, and why would invoking the tracing workflow here be overhead rather than help?
