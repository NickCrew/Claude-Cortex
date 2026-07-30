# Tracing Across Distributed Boundaries

The core workflow in `SKILL.md` applies the same way whether you're tracing
through function calls in one process or across a distributed system. This
reference shows the boundary types you'll cross most often, and a worked
example that crosses several of them in one trace.

## Boundary Types

| Boundary | What "one step upstream" means | Typical evidence source |
|---|---|---|
| Function call | The caller that passed this argument | Stack trace, code read |
| Service request | The client that issued this HTTP/RPC call | Request logs, trace ID |
| Queue/event | The producer that published this message | Message headers, event log |
| Database | The writer that produced this row/value | Audit table, change log, WAL |
| Scheduled job | The run that executed and what it read | Job run log, job history |
| Configuration | The change that altered this value | Config change log, git history |
| Deployment | The release that shipped this behavior | Deploy log, release tag, SHA |

Distributed traces rarely cross just one of these — a single symptom often
requires moving from a database boundary to a service boundary to a queue
boundary before reaching a trigger.

## Correlation Across Boundaries

Each boundary type needs its own identifier to link forward and backward:

- Service requests: request ID or trace ID (W3C traceparent, X-Request-ID).
- Queue messages: message ID, plus whatever correlation ID the producer
  attached.
- Database writes: a transaction ID or an audit column (`updated_by`,
  `updated_at`, `source_job_id`).
- Deployments: the commit SHA or release tag active at the time.

If a boundary has no correlation ID and you can't add one safely, that's a
detection gap worth naming in the final report — not something to paper
over with an assumption.

## Worked Example: Wrong Tax Jurisdiction on an Invoice

**Symptom:** An invoice PDF shows the wrong tax jurisdiction for a customer
who has always been in the same jurisdiction.

**Boundary 1 — PDF renderer (function call).** Reads `invoice.tax_jurisdiction`
directly from the invoice record. No computation happens here; the field is
already wrong by the time the renderer touches it. Confidence: confirmed by
code read.

**Boundary 2 — Invoice record (database).** The `invoices` table shows
`tax_jurisdiction = 'NY'` written by `billing-service` at 03:14 UTC.
Confidence: confirmed by row audit columns (`updated_by=billing-service`,
`updated_at=03:14:02`).

**Boundary 3 — billing-service (service request).** Logs show it received
`tax_jurisdiction=NY` in the response body from a call to
`jurisdiction-lookup-service` at 03:13:58 UTC, correlated by request ID.
Confidence: confirmed by request log.

**Boundary 4 — jurisdiction-lookup-service (function call + database).**
This service resolves jurisdiction from the customer's *billing address on
file*, not their current address. Logs show it read
`customer.billing_address = <old NY address>`. Confidence: confirmed by log.

**Boundary 5 — customer record (database, dead end reached).** The customer's
`current_address` was updated to a new state two weeks ago, but
`billing_address` was never updated — there is no job or event that
synchronizes the two fields. No log or audit trail links this decision to a
specific commit; it appears to be how the schema has always worked.

**Chain:**
- **Trigger:** Customer's address changed two weeks ago; `billing_address`
  was never updated because nothing keeps it in sync with `current_address`.
- **Mechanism:** `jurisdiction-lookup-service` resolves from
  `billing_address`, propagating the stale value through
  `billing-service` into the invoice record and then the PDF.
- **Contributing conditions:** No sync job or event between the address-change
  flow and `billing_address`; no validation at invoice-generation time that
  cross-checks jurisdiction against current address.
- **Detection gap:** No test or monitor compares `billing_address` against
  `current_address` for drift, so this can silently persist indefinitely.

**Verify forward:** Simulating an address change without a corresponding
`billing_address` update reproduces the same stale jurisdiction on a new
invoice — the chain holds.

Note this is reported as trigger + mechanism + contributing conditions +
detection gap, not compressed into a single "root cause is
jurisdiction-lookup-service" statement, which would obscure that the real
gap is upstream of that service, in address-change propagation.
