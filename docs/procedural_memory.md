# Procedural memory

OTA-Memory treats reusable workflows and operating rules as L4 procedural memory. L4 records require stronger review than episodic observations or semantic projections.

## Iteration 1: procedure candidates

`memory.procedure.record_candidate` records a source-backed, append-first proposal. It requires:

- `name`
- `summary`
- `steps`

Optional fields preserve applicability, constraints, scope, authority, confidence, source reference, tags, actor, and write reason.

The local development CLI equivalent is:

```text
python -m memory_api.cli record-procedure-candidate \
  --db .data/proofmem.sqlite3 \
  --name "Release verification" \
  --summary "Verify runtime evidence before reporting a release." \
  --steps "1. Run validation. 2. Check deployed runtime. 3. Record receipts." \
  --scope-id ota-memory \
  --authority example-user \
  --source-ref issue:32
```

## Storage and provenance

A candidate is stored as an unreviewed observation with a source whose channel is `procedure_candidate`. Source metadata identifies:

- memory tier `L4`;
- candidate/advisory state;
- requirement for a dedicated approval receipt;
- procedure name and scope;
- authority, confidence, source reference, and tags.

The observation body is deterministic, human-readable Markdown. The write remains audited through the normal append policy.

## Iteration 2: deterministic approval receipts

Approval is a two-step read-only workflow.

First, `memory.procedure.review_candidate` opens SQLite in read-only mode and returns a `ProcedureCandidateReview` containing the exact candidate snapshot and its SHA-256 digest. The snapshot binds:

- candidate and source IDs;
- exact observation content and normalized JSON;
- observation confidence, trust, review status, and creation time;
- source kind, channel, actor, creation time, raw source JSON, and parsed source metadata;
- scope, authority, and confidence.

Then `memory.procedure.approve_candidate` accepts the candidate ID, reviewed digest, approval actor, reason, and procedure version. It re-reads the candidate, requires it to remain a source-backed `procedure_candidate` with status `unreviewed`, recomputes the candidate digest, and returns a deterministic `ProcedureApprovalReceipt` only when the reviewed digest still matches.

```text
python -m memory_api.cli review-procedure-candidate \
  --db .data/proofmem.sqlite3 \
  --candidate-id obs_x

python -m memory_api.cli approve-procedure-candidate \
  --db .data/proofmem.sqlite3 \
  --candidate-id obs_x \
  --reviewed-candidate-digest <reviewed-sha256> \
  --actor example-user \
  --reason "Reviewed and approved" \
  --procedure-version 1.0.0
```

The approval digest binds the actor, reason, version, current candidate digest, and full snapshot. Identical reviewed state and approval inputs produce identical receipts. Rejected approvals have no approval digest and no approved snapshot.

Neither operation writes an audit row, changes review status, exposes the candidate to normal recall, creates an approved procedure record, or enables execution. Tests verify byte-for-byte database stability for successful and rejected paths.

## Iteration 3: approval-bound activation

`memory.procedure.activate_approved` accepts one serialized `ProcedureApprovalReceipt`. Before any write it validates the receipt's embedded candidate snapshot, candidate digest, reviewed digest, approval actor, reason, version, and approval digest. It then opens one SQLite transaction, re-reads the candidate, and requires the current unreviewed candidate to match the approved snapshot exactly.

A successful activation atomically:

- creates one first-class `approved_procedures` record;
- stores the immutable candidate snapshot and both digests;
- marks the source candidate `promoted` through the dedicated procedure path;
- creates an `observation -> procedure` `promotes_to` link;
- writes procedure, candidate-transition, and link audit records containing both digests.

```text
python -m memory_api.cli activate-approved-procedure \
  --db .data/proofmem.sqlite3 \
  --approval-json '<serialized ProcedureApprovalReceipt>'

python -m memory_api.cli list-approved-procedures \
  --db .data/proofmem.sqlite3 \
  --scope-type project \
  --scope-id ota-memory
```

The procedure ID is derived from the approval digest. Exact replay returns the existing record and link without new writes. Candidate/version or scope/name/version collisions with a different approval are rejected. Stale, malformed, or tampered receipts roll back without changing database bytes or logical state.

Approved procedures are inspectable through local list/get commands and record tracing, but neither the approved record nor its promoted candidate is available to ordinary search or relevant-context recall. No procedure execution or tool-policy enforcement exists in this iteration.

## Iteration 4: approved procedure lifecycle

`memory.procedure.transition_lifecycle` performs exactly one explicit transition from `approved` to `retired` or `superseded`. The caller must supply the procedure ID, its expected current approval digest, actor, reason, and target status. Supersession additionally requires an explicit replacement procedure ID.

Before writing, OTA-Memory verifies that the current record exists, is still approved, and retains the expected approval digest. A replacement must be a different approved record with the same scope and procedure name, a different version, and a different approval digest. No version ordering or replacement inference is performed.

A successful retirement atomically updates the procedure and creates a digest-bound `retires` lifecycle link on that procedure. A successful supersession updates the old procedure and creates a `replacement -> old` `supersedes` link. Both paths write procedure and relationship audits containing a deterministic transition digest and the relevant approval digests.

```text
python -m memory_api.cli transition-approved-procedure \
  --db .data/proofmem.sqlite3 \
  --procedure-id proc_old \
  --expected-approval-digest <old-approval-sha256> \
  --target-status superseded \
  --replacement-procedure-id proc_new \
  --actor example-user \
  --reason "Adopt reviewed version 2"

python -m memory_api.cli list-approved-procedures \
  --db .data/proofmem.sqlite3 \
  --status all
```

Default list inspection returns only `approved` procedures. `--status retired`, `--status superseded`, or `--status all` exposes historical lifecycle state; direct get and trace remain available for every state. Exact replay returns the existing link and receipt without duplicate writes. Stale digests, malformed transitions, missing or incompatible replacements, self-supersession, and conflicting replays leave the database unchanged.

Lifecycle state does not add procedures or candidates to ordinary recall and does not enable execution, tool selection, or automatic policy enforcement.

## Safety boundary

Unapproved procedure candidates:

- appear in the unreviewed review queue;
- are excluded from normal search and relevant-context recall;
- cannot be changed to `reviewed` or `promoted` through generic review administration;
- cannot use generic observation-to-project or observation-to-preference promotion;
- cannot be executed as procedures.

Rejection, supersession, and forgetting remain available so unsafe or obsolete candidates can be retired without destructive history rewriting.

## Deferred work

Approved procedure selection, applicability evaluation, recall injection, and execution remain out of scope until conflict handling, scope enforcement, runtime receipts, and tool-policy semantics are defined and tested independently.
