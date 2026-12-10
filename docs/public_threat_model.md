# Public threat model

## Purpose

This document states the security boundary of the reference local-first memory implementation. It describes what the default lifecycle is designed to prevent, what it assumes about the host, and what remains outside the security model. It is not a claim that memory software can make an untrusted host or operating-system administrator safe.

## Protected assets

The main protected assets are:

- durable memory content and source provenance;
- the stable logical owner bound to a store;
- the integrity of explicit writes and lifecycle transitions;
- answer-time exclusion of inactive or stale evidence;
- migration-ledger and database integrity;
- backups and exported records;
- audit records used to reconstruct who/what caused a durable mutation.

## Trust boundary

The trusted host selects the local database path and stable `owner_agent_id`. Those values are configuration outside the provider/model-facing lifecycle payload. The default agent-facing surface is limited to `memory.begin_turn`, `memory.commit_turn`, and `memory.flush_session`.

Provider, model, project, workspace, thread, session, and user identifiers are untrusted provenance/scope inputs unless the host independently authenticates and binds them. They do not grant cross-owner access. One store has one stable logical owner; a mismatched owner fails closed, and an unbound legacy store is quarantined from normal lifecycle use.

The model and conversation text are treated as untrusted inputs. Recall may inform the model, but recall itself does not create durable memory. Durable writes require explicit selected candidates or explicit lifecycle actions.

See `docs/memory_boundary_policy.md` and `docs/web_chat_lifecycle_contract.md` for the normative boundary.

## Threats and mitigations

### Memory poisoning and prompt-induced writes

**Threat:** hostile or misleading conversation content attempts to become durable memory simply because it appeared in a chat, or asks the model to store arbitrary claims.

**Mitigations:** begin-turn recall does not persist content; durable writes use explicit candidates with a write policy; unknown/untrusted write cases default toward review rather than implicit promotion; full transcript ingestion is not the default lifecycle. Hosts remain responsible for deciding which candidates are trustworthy enough to commit.

**Residual risk:** a compromised or badly designed host can still explicitly approve malicious candidates. This implementation cannot determine truth merely from text.

### Owner/store routing spoofing and cross-owner access

**Threat:** provider/model payloads inject an alternate owner, database path, tenant, project, or scope identifier to read or write another agent's store.

**Mitigations:** trusted host configuration binds `owner_agent_id` and database path outside provider-visible operation arguments; owner mismatch fails closed; secondary scope identifiers do not override durable ownership; the default provider schemas are closed. Same-project association is insufficient to grant another stable owner's memory.

**Residual risk:** the host integration must authenticate callers and must not expose an alternate uncontrolled database-selection path around the lifecycle adapter.

### Provider/tool identity spoofing

**Threat:** a model-controlled provider/thread/session/user identifier is mistaken for an authorization principal.

**Mitigations:** these identifiers are recorded as provenance/scope only. Stable ownership comes from trusted host/store configuration. Audit/source records keep caller provenance separate from the trusted owner actor.

### Stale-memory reuse

**Threat:** corrected, forgotten, expired, or superseded information remains eligible for normal recall and is reused in an answer.

**Mitigations:** correction, forgetting, and supersession are explicit lifecycle actions; inactive records receive review state and are filtered from normal context; typed lifecycle links preserve why a record became inactive; provenance on the original durable record remains available for audit.

**Residual risk:** an application that bypasses normal retrieval or directly queries inactive rows can re-expose stale data. Deactivation is not physical erasure.

### Deletion/forgetting misunderstandings

**Threat:** a user or integrator assumes `forget` means every byte is physically deleted from the database, backups, logs, or external systems.

**Mitigations:** normal forget is a provenance-preserving deactivation contract, not secure erasure. The inactive record is hidden from normal recall while lifecycle/audit evidence is retained. Backup and export copies have their own lifecycle and must be handled separately.

**Residual risk:** secure deletion across copied databases, filesystem snapshots, backups, or external logs is an operational concern outside the normal forget operation.

### Replay, duplicate, and conflicting writes

**Threat:** retried requests or concurrent callers duplicate a durable mutation or reuse the same idempotency key with a different payload.

**Mitigations:** lifecycle requests are idempotency-bound. Exact replays return the prior result; same-key/different-payload conflicts are rejected rather than silently applying a second effect. Write audits and lifecycle receipts preserve the mutation record.

### Migration or persistence drift

**Threat:** schema migration bytes change after application, a migration ledger is inconsistent, or an upgrade silently repairs unknown state.

**Mitigations:** accepted migration files are immutable/checksum-bound; migration-ledger mismatches fail closed; database initialization applies ordered migrations; administrative repair is explicit and narrowly scoped. `doctor` and integrity checks are part of operational validation.

**Residual risk:** direct database/file modification by a privileged local actor can still corrupt state. The reference backend is not a cryptographically tamper-evident ledger.

### Backup, export, and local-file leakage

**Threat:** an attacker obtains a SQLite database, backup, export, or filesystem copy containing memory or provenance.

**Mitigations:** backup/export are explicit administrative operations rather than model-facing calls. Operators should restrict filesystem permissions, storage access, retention, and transfer of database copies. Public benchmark fixtures must not contain production conversations or backups.

**Residual risk:** data at rest is only as protected as the host/filesystem controls around it. The reference implementation does not itself provide disk encryption or a remote key-management boundary.

### Local host or package compromise

**Threat:** an attacker controls the process account, replaces the package, patches the lifecycle adapter, or edits the SQLite database directly.

**Mitigations:** package/source checks, migration integrity, release hashes, audits, and validation can detect some drift in managed deployments.

**Residual risk:** a fully compromised trusted host is outside the application trust boundary. Such an attacker can bypass normal API checks, read local data, or alter execution.

## Security-relevant regression evidence

The clean public test surface includes coverage for lifecycle behavior, answer-time stale-context exclusion, audit diagnostics, store ownership, migration checkout portability and ledger integrity, plus provider/reference conformance. Security-sensitive changes should add a focused regression where practical and pass the repository quality and Standard Validation gates.

Representative public tests include:

- `tests/test_store_ownership.py`;
- `tests/test_lifecycle.py`;
- `tests/test_lifecycle_commit.py`;
- `tests/test_lifecycle_flush.py`;
- `tests/test_lifecycle_answer_context.py`;
- `tests/test_lifecycle_audit_diagnostics.py`;
- `tests/test_migration_checkout_portability.py`;
- `tests/test_migration_ledger_v2_contract.py`;
- `tests/test_migration_ledger_v2_implementation.py`;
- `tests/test_reference_provider_tools.py`;
- `tests/test_reference_web_chat_adapter.py`.

## Non-goals and assumptions

This reference implementation does not provide:

- a sandbox against a malicious local administrator;
- cryptographic tamper evidence for the database or audit log;
- a general multi-owner/team authorization model;
- automatic truth verification for candidate memories;
- guaranteed secure erasure from every backup, snapshot, or external log;
- protection for an integration that deliberately bypasses the owner-bound lifecycle adapter;
- a complete defense against prompt injection in the surrounding agent/application.

A deployment should combine this memory boundary with normal host authentication, OS/filesystem security, secret management, backup controls, dependency management, and incident response.

## Disclosure and publication gates

Use `SECURITY.md` for vulnerability reporting. The future public repository must bind a real private reporting contact before its first public release. The public project license and contributor-signoff policy are separate owner decisions; this threat model does not select or imply them.
