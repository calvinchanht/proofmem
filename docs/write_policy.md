# Write policy

OTA-Memory separates write intent into small policy classes.

## Current classes

- `append`: source, observation, and event writes. These should create new records.
- `projection`: project, task, and preference upserts. These maintain current canonical projections.
- `link`: correction, forgetting, conflict, and supersession relationships.
- `admin`: local backup/export/import/doctor operations.
- `unknown`: unclassified actions. These should require review before becoming canonical behavior.

## Current rule

Raw observations/events are append-first. Canonical projections may be upserted by explicit projection operations. Corrections/conflicts/supersession should be represented by links rather than destructive rewrites.


## High-level action classification

The write policy now classifies higher-level helper actions, not just primitive adapter actions:

- `log_release` and `log_usage_result` are append writes.
- `promote_observation_to_project` and `promote_observation_to_preference` are projection writes.
- `resolve_conflict` is a link/review write.
- read-only operations such as `usage_report` are classified as read/allowed.
- unknown future writes remain `review` by default.
