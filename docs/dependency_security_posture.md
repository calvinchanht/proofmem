# Dependency and import security posture

This document is a public-neutral, reproducible security checkpoint for the current clean package surface. It is deliberately narrower than a security certification: the dependency-advisory evidence remains the **dated 2026-08-25** snapshot, while the pinned Bandit finding set remains the dated **2026-08-28** snapshot and was source-revalidated unchanged on **2026-08-31** after the lifecycle-outcome ranking change. The **2026-10-15** #119 recall-observability re-verification was bounded to source-diff review plus the three existing adversarial import/backup regressions; it found no dependency/import/backup/SQL-construction contract change and all three regressions remained green. It did not rerun Bandit and therefore does not refresh the dated scanner snapshot. Any later code, dependency, advisory-database, or scanner change requires re-verification.

## Dependency floors

The core package has **zero mandatory runtime dependencies**. The current build floor is `setuptools>=83.0.0`; the optional browser group uses `requests>=2.33.0,<3` and `websocket-client>=1.8,<2`.

At the frozen `pip-audit==2.10.1` snapshot, the earlier minimums were not clean: `setuptools==77.0.1` had two recorded advisories whose required fixes reached `83.0.0`, while `requests==2.31.0` had three recorded advisories whose required fixes reached `2.33.0`. The proposed floors and the then-current resolved environments were clean in that snapshot. This is **not** a claim that those versions remain vulnerability-free forever; releases must re-run dependency auditing against the then-current advisory database.

## Static-analysis snapshot

Pinned `bandit==1.9.4` reported **23** findings, all `B608` dynamic-SQL warnings: 23 medium severity findings, with 13 low-confidence and 10 medium-confidence results. The snapshot retained every warning and used **zero `nosec` suppressions**. The reviewed warnings came from fixed schema fragments, finite schema selections, fixed table/column mappings, or parameterized clause shapes. A fresh 2026-08-31 source scan after the lifecycle-outcome ranking change reproduced the same 23-warning set with no new finding.

Bandit did **not** find the actionable import-column injection described below. Therefore this project does not claim that a scanner-only pass is sufficient, nor that Bandit had zero findings.

## Adversarial review

Separate adversarial review has found and fixed three actionable source-level failures that Bandit did not identify.

First, a SQL-bearing imported JSON column key could alter SQL identifier construction before hardening. The current importer derives allowed column identifiers from SQLite `pragma_table_info(?)`, rejects unexpected row keys before constructing the insert statement, and rolls the import transaction back on rejection. The regression requires the malicious column key to raise `ValueError` and leave both `sources` and `observations` empty.

Second, backing a database up to its own source path could hang inside SQLite backup until the caller timed out. Third, asking for a backup of a nonexistent source silently created an empty source database and a 4096-byte output, then reported success. The current backup helper now requires the source to already be a regular file and rejects source/output aliases before opening the destination. Regressions cover the missing-source case plus exact-path and hard-link aliases while proving the source database remains healthy.

These behaviors are validated directly against the current package source rather than relying on private repository history.

## What this checkpoint does and does not claim

It supports these bounded statements:

- current package metadata preserves zero mandatory runtime dependencies and the audited dependency floors;
- the dated scanner snapshot remains bound to the current **49-file exported** normalized `memory_api` Python source set; the pre-existing clean-export-only `host_orchestration.py` exclusion remains outside that public identity;
- all 23 Bandit warnings remain visible and classified, with no suppression trick;
- three actionable source-level issues were found by adversarial review and are covered by fail-closed regressions: one import-column injection plus two backup safety failures;
- the public security posture must be regenerated when source, dependency floors, scanner/advisory evidence, or the import contract changes.

It does **not** claim zero vulnerabilities, complete security, perpetual advisory cleanliness, or release readiness. Final public release policy, naming, licensing, contacts, signing, and repository publication remain separate decisions.
