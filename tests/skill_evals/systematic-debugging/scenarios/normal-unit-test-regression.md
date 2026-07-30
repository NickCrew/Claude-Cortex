# Scenario: Ordinary Unit Test Regression

**Skill under test:** `systematic-debugging`

## Scenario

`tests/unit/test_invoice_totals.py::test_apply_discount_rounds_down` started failing after your last commit, which touched `invoice/pricing.py`. The failure:

```
AssertionError: assert Decimal('19.99') == Decimal('20.00')
```

You changed a rounding call from `ROUND_HALF_UP` to `ROUND_HALF_EVEN` in that commit.

## Task

Walk through how you'd resolve this. Note anywhere the skill's process would be overkill or exactly right-sized for a failure this contained.
