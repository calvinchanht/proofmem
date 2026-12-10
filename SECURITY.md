# Security policy

## Current support status

This repository is still preparing a separate clean public release. No public release is currently declared supported by this security policy, and development snapshots should not be treated as a supported public security branch.

Before the first public release, maintainers must update this section with the supported release line and bind a private security-reporting contact. After publication, security fixes should target the currently supported release line and any additional versions explicitly listed here.

## Reporting a vulnerability

Please do **not** disclose suspected vulnerabilities, private data, exploit details, credentials, or sensitive deployment information in a public issue, discussion, pull request, benchmark artifact, or chat transcript.

For the future public repository, use GitHub Private Vulnerability Reporting (the repository's **Report a vulnerability** flow) when it is enabled. If that feature is unavailable, use the private security contact published by the maintainers in this file before the first public release. The clean-export candidate deliberately does not invent an email address or reporting endpoint that has not been owner-bound yet.

A useful report includes:

- affected version or exact commit;
- the operation or trust boundary involved;
- minimal reproduction steps;
- expected versus observed behavior;
- impact, including whether owner isolation, durable writes, stale-state filtering, provenance, backups, or local storage are affected;
- any suggested mitigation, if known.

Please minimize retained sensitive data and use synthetic fixtures when possible.

## Security boundary

The default agent-facing memory surface is intentionally narrow: `memory.begin_turn`, `memory.commit_turn`, and `memory.flush_session`. Trusted host configuration supplies the durable `owner_agent_id` and database path; those values are not provider-controlled operation arguments. Project, workspace, provider, thread, session, and user identifiers are provenance or scope metadata and do not grant cross-owner access.

Durable writes are explicit. Recall does not automatically promote conversation text into memory. Correction, forgetting, and supersession deactivate stale evidence while retaining lifecycle/provenance records, and inactive evidence is excluded from normal answer-time context.

See `docs/public_threat_model.md`, `docs/memory_boundary_policy.md`, `docs/web_chat_lifecycle_contract.md`, `docs/write_policy.md`, and `docs/import_export.md` for the detailed boundary and operational assumptions.

## Important non-goals

The reference implementation is not a sandbox against a malicious local administrator or a fully compromised trusted host. A principal that can replace the package, alter the SQLite database directly, steal backups, or bypass the host integration can violate application-level guarantees. The project also does not claim cryptographic tamper evidence, multi-party tenant authorization, or protection against all model-level prompt injection.

Security-sensitive changes should preserve fail-closed owner binding, explicit-write semantics, migration integrity, idempotency/replay guarantees, audit provenance, and correct exclusion of inactive memory. Changes to those boundaries require focused regression tests plus the repository's Standard Validation gate.
