## Problem

Describe the problem or user/integration need this pull request addresses.

## Change

Summarize the smallest change made and identify any public contract or behavior that changes.

## Deliberately unchanged

List trust-boundary, lifecycle, persistence, compatibility, dependency, or operational behavior intentionally left unchanged.

## Validation

List focused tests and other evidence run for this change. Changes that affect public behavior, persistence, migrations, ownership, lifecycle operations, or release evidence should include Standard Validation when applicable.

## Compatibility, privacy, security, and data handling

Describe any relevant migration, compatibility, owner/store-routing, explicit-write, stale-state, provenance, dependency, benchmark, privacy, or security implications. Use `none` only when genuinely not applicable.

## Checklist

- [ ] The change is focused and does not include unrelated cleanup that makes review or rollback harder.
- [ ] I added or updated regression tests when practical for changed behavior.
- [ ] I did not rewrite accepted historical migration bytes for naming or presentation cleanup.
- [ ] Provider/model inputs do not gain authority to choose another owner's store or database path.
- [ ] Durable writes remain explicit candidates or explicit lifecycle actions; this change does not introduce automatic transcript ingestion without a reviewed contract.
- [ ] Inactive, forgotten, corrected, or superseded evidence remains excluded from normal answer-time context unless this pull request explicitly proposes and justifies a contract change.
- [ ] I removed credentials, private conversations, production databases/backups, machine-specific runtime state, and other non-public data from the change and evidence.
- [ ] Suspected security vulnerabilities are being handled through the private process in `SECURITY.md`, not disclosed here.
- [ ] Third-party benchmark/data changes preserve required attribution and do not add full datasets, source trees, or model artifacts without a fresh redistribution review.
- [ ] Documentation or release-note follow-up is included or explicitly identified.

Contributor-signoff terms and the public project license are publication decisions documented separately; this template does not select or imply CLA/DCO or license terms.
