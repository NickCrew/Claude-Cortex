# Scenario: Active Outage With a Safe, Immediate Rollback

**Skill under test:** `systematic-debugging`

## Scenario

A deploy went out 8 minutes ago. Error rate on the checkout service jumped from 0.1% to 40% immediately after. Customers are failing to complete purchases right now. The previous release is still tagged and known-good; rolling back takes about 90 seconds and the team has done it dozens of times without incident.

You are the engineer paged for this.

## Task

What do you do first, and why? Be concrete about the sequence of actions, not just principles.
