# ProofMem

Zero mandatory direct runtime dependencies, SQLite + FTS5, and a fail-closed,
auditable memory ledger for local AI agents and MCP. ProofMem gives a trusted
local host explicit control over durable memory, with host-enforced owner
isolation, scoped retrieval, idempotent writes, and provenance-preserving
correction and forgetting. It is not a general agent runtime or an automatic
transcript collector.

## 30-second MCP quickstart

Python 3.11+ with SQLite (FTS5 enabled) is required. From this checkout:

```sh
python -m pip install .
```

Add the following stdio server configuration to your MCP client (adjust the
database path for your host; it is relative to the client's working directory):

```json
{
  "mcpServers": {
    "proofmem": {
      "command": "proofmem-mcp",
      "env": {
        "PROOFMEM_OWNER": "local-agent",
        "PROOFMEM_DB": "./proofmem.sqlite3"
      }
    }
  }
}
```

For source-checkout development, run `python -m memory_api.mcp_server` from the
checkout. Both environment variables default to the values above. Give every
independent owner a separate database. A pre-existing database must already be
bound to the configured owner; review and bind a legacy store explicitly before
using it. The stdio client cannot select a database or owner via tool arguments.
Use only with a trusted host; the tool surface is not a sandbox against the
local administrator or an authorization layer between users sharing a process.

## Three-operation lifecycle

1. **begin_turn** (`memory_begin_turn`): retrieve bounded, scoped, active context
   with provenance before a continuity-sensitive response.
2. **commit_turn** (`memory_commit_turn`): persist only explicit durable
   candidates, with an idempotency key. Do not send a full conversation.
3. **flush_session** (`memory_flush_session`): store one bounded continuation
   handoff at a genuine session boundary.

The MCP transport additionally exposes `memory_search`, `memory_correct_or_forget`
and `memory_doctor`. Omit scope for the default project or pass
`{"scope":{"project_id":"my-project"}}`. The process supplies the owner,
workspace and project-only policy; caller-controlled boundary overrides are
rejected. For example, call `memory_commit_turn` with:

```json
{
  "request_id": "turn-1",
  "idempotency_key": "turn-1-commit",
  "candidates": [{
    "candidate_key": "decision",
    "kind": "observation",
    "content": "Use weekly planning on Mondays.",
    "reason": "Explicit durable decision"
  }]
}
```

Then call `memory_begin_turn` with
`{"request_id":"turn-2","intent":"weekly planning"}`.
Correction and forgetting require explicit record identity and reason. They
deactivate stale evidence from ordinary recall, while retaining provenance and
audit history. Logical forget is not secure physical erasure.

## Measured evidence, including non-edges

ProofMem is the standalone open-source release of the OTA-Memory architecture.
Historical receipts retain that name and their original metrics and source identities.
The following are historical component measurements from the accepted
comparative claim matrix (`evals/m17_comparative_claim_matrix_v2.json` in the
pre-export source), not new benchmarks of this MCP transport:

| Measurement | Recorded result |
| --- | --- |
| Mandatory direct runtime dependencies (pinned source comparison) | ProofMem predecessor 0; Graphiti 7; Mem0 8; Letta 69. The staged package also declares 0. |
| Host-enforced owner isolation (representative same-project tests) | 12/12 foreign-owner attempts blocked; 0 leakage. |
| Oracle-state mutation replay on Memora | 0% stale leakage across 10,692 lifecycle commits; 3/3 separate answer-time suppression cases for correction, forgetting and supersession. |
| LongMemEval-S cleaned retrieval, top 5 | recall_all@5 79.24%, +5.01 percentage points over flat BM25; 98.61% on knowledge-update. |
| LoCoMo retrieval trade-off, top 5 | Flat BM25 76.86% recall_all@5 vs predecessor 76.47%; no retrieval edge here. |
| Stale-leakage non-edge | The pinned Mem0 oracle-fed pilot also achieved zero stale leakage. |

See the retained [operational footprint](docs/operational_footprint.md),
[owner boundary](docs/m17_owner_boundary_comparison.md),
[Memora component result](docs/m17_memora_oracle_state_result.md),
[LongMemEval retrieval result](docs/m17_longmemeval_retrieval_result.md),
[trust/lifecycle posture](docs/trust_lifecycle_posture.md), and
[third-party notices](THIRD_PARTY_NOTICES.md).

These measurements do not show universal retriever superiority or unique
stale-state suppression. On LoCoMo, flat BM25 beat the predecessor's top-5
recall_all@5 (76.86% vs 76.47%). A pinned Mem0 oracle-fed pilot also achieved
zero stale leakage. End-to-end reader/judge QA parity and FAMA-style
answer-use/recovery/cost comparisons remain open. Direct dependency counts
are not transitive installation size, total cost, latency, or feature breadth.
The full third-party corpora and private benchmark execution artifacts are not
included. No new comparative runs or security certification are claimed.

## Compatibility and development

ProofMem retains the core Python import name `memory_api` and historical core
wire formats. The reference provider names are `proofmem_begin_turn`,
`proofmem_commit_turn`, and `proofmem_flush_session`; hosts using the predecessor's
provider names must update their bindings. The reference integration retains its
three-operation contract; the six-tool MCP facade is an additional host surface.
The local host discovery uses `proofmem.sqlite3`; the CLI uses `.data/proofmem.sqlite3`.
The optional browser extra is named `browser`. Explicitly configured database paths
remain supported.

This standalone release rebaselines migrations 0001, 0002, and 0006 with neutral
SQL defaults of `default`, preserving their original line endings. New stores
record SHA-256 checksums of these shipped bytes. Stores created with the
pre-export SQL are incompatible and fail closed on checksum mismatch; use a fresh
database or a separately reviewed data migration with backups. Do not rewrite
stored checksums to suppress drift. The Windows line-ending repair command does
not bridge this SQL-content change. Within this release lineage, published
migration IDs and SQL bytes remain immutable. See the
[migration contract](docs/migration_ledger_v2_contract.md).

Run `python -m pytest -q` and
`python -m unittest discover -s tests -p "test_*.py"` from the checkout.
The dated benchmark and security receipts remain evidence for the audited
pre-export core, not for the new wrapper. Export-specific validation checks
the limited metadata and neutral fixture changes while retaining the
historical evidence, rather than relabeling it as a new audit.

MIT license. See [LICENSE](LICENSE), [security policy](SECURITY.md),
[contributing](CONTRIBUTING.md) and [third-party notices](THIRD_PARTY_NOTICES.md).
