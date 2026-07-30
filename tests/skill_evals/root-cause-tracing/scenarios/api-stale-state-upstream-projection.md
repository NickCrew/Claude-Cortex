# Scenario: An API Reports Stale State Caused by an Upstream Projection

**Skill under test:** `root-cause-tracing`

## Scenario

`GET /accounts/:id/balance` intermittently returns a balance that's one transaction behind. The balance field is read directly from an `account_balances` read-model table. That table is populated by a projection worker that consumes an event stream and updates the row on each `TransactionCompleted` event.

There is no error anywhere — the API, the projection worker, and the event stream all report healthy. The data is just stale for a window of a few seconds after a transaction.

## Task

Trace this across the service boundary (API → read-model → projection worker → event stream → transaction service). What's the immediate mechanism, and what's upstream of it? Is "the projection worker is slow" a root cause, or a symptom needing further tracing?
