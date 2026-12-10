# M17 pinned Letta trust-boundary comparison

Status: frozen source-contract evidence for Issue #90.

## Question

After Mem0 showed that oracle-fed update/delete stale-state suppression is not unique to OTA-Memory, and Graphiti showed that rich provenance/temporal history is not unique either, this comparison asks a narrower question:

> Does another mature OSS agent-memory system already provide the same trusted identity boundary and provenance-preserving lifecycle behavior that OTA-Memory is considering as its differentiator?

The comparator is Letta OSS `0.16.8`, exact commit `1131535716e8a31c9a437f8695e25ac98f203a24`, tree `8d53781fa7c433a2071b578fcbae67b68063fa10`.

This is a **source-contract probe**, not a live authorization/security test. It launches no Letta server, database, model, sandbox, or embedding path.

## Reproduced Letta findings

### 1. Letta has real organization-scoped data access

Pinned Letta is materially stronger than a bare caller-filtered library surface.

The inspected block REST routes resolve an actor and pass that actor into the block manager. At the data layer:

- block creation assigns `organization_id=actor.organization_id`;
- block list applies the organization access predicate and an explicit `BlockModel.organization_id == actor.organization_id` filter;
- read, update, and delete load the block with the selected actor;
- the generic organization access predicate constrains the query to `cls.organization_id == actor.organization_id`.

Therefore OTA-Memory should **not** claim that server-side organization isolation is unique.

### 2. The inspected OSS REST identity boundary still differs from OTA's host-owned durable owner

The same pinned REST dependency accepts the `user_id` request header as `actor_id`, and `get_actor_or_default_async` resolves the requested actor ID (or the default actor when permitted).

Letta's optional secure mode protects non-health routes with a single generated server password accepted through `Authorization: Bearer ...` or `X-BARE-PASSWORD`. In the inspected middleware, that password check does not bind a particular password/credential to the `user_id` actor header.

This is **not a Letta vulnerability claim**. A deployment can put a trusted reverse proxy, managed authentication layer, or other principal-binding policy in front of these routes. The measured source-contract difference is narrower:

- OTA-Memory's provider lifecycle schema does not expose `owner_agent_id` or store selection at all; trusted host/store configuration fixes the durable owner.
- Pinned Letta OSS has genuine organization-scoped storage once an actor is selected, but the inspected REST surface includes caller-visible actor selection and the optional built-in server-password middleware is not itself an actor-binding mechanism.

This weakens an overbroad "OTA uniquely has access control" claim while preserving a narrower **host-owned durable-owner boundary** hypothesis.

### 3. Letta also has meaningful history primitives

Pinned Letta's `BlockHistory` stores:

- block value/description/label/limit;
- arbitrary block metadata;
- editor `actor_type` and `actor_id`;
- a monotonically ordered checkpoint sequence.

The block manager provides explicit checkpoint, undo, and redo functions and uses optimistic locking on the current block version. OTA-Memory therefore should not claim generic history, actor-attributed history, or optimistic state revision as unique concepts.

### 4. Letta BlockHistory is not the same lifecycle-deactivation contract

The inspected normal block-update method does not call `checkpoint_block_async`, and the pinned `letta/` production package contains no call site invoking that checkpoint method. Applications can still invoke the service method directly; this observation only characterizes the pinned built-in production call graph.

More importantly for the OTA comparison:

- `BlockHistory` has no probed typed `superseded` / `forgotten` state;
- it has no typed `corrects` / `forgets` lifecycle link;
- deleting a block performs a hard delete;
- the `BlockHistory.block_id` foreign key uses `ondelete="CASCADE"`, with the source comment explicitly noting that history is deleted when the block is deleted.

By contrast, accepted OTA evidence retains arbitrary source refs on the original durable record after correction/forget, records an explicit lifecycle link, marks the target inactive, and excludes it from normal recall.

This does not mean a Letta application cannot build an append-only audit log or provenance store around the product. It means that the inspected built-in block/history contract is not the same provenance-preserving tombstone/deactivation model.

## What this changes about the OTA-Memory claim

The benchmark program has now produced three important negative controls:

1. **Mem0 OSS:** explicit oracle-fed update/delete can suppress stale state perfectly on the stratified pilot, so stale-state deletion alone is not an OTA edge.
2. **Graphiti OSS:** rich provenance, graph relations, and bi-temporal history are real competitor strengths, so provenance/history/temporal reasoning are not uniquely OTA concepts.
3. **Letta OSS:** organization-scoped server data access and actor-attributed checkpoint history are also real, so generic server isolation/history are not uniquely OTA concepts.

The surviving hypothesis is correspondingly more specific:

> **OTA-Memory's differentiator may be the combination of a compact host-owned durable-owner boundary, explicit candidate-only durable writes, and provenance-preserving typed correction/forget deactivation, delivered through a small local-first lifecycle contract.**

That is stronger research discipline than claiming that any one primitive is novel.

## Product implications

This comparison does **not** justify replacing OTA-Memory with Letta. Letta is a broader stateful-agent platform with valuable capabilities, while OTA-Memory is deliberately a narrower memory control plane. They optimize different product boundaries.

It also does not justify copying Letta wholesale. The useful lessons are:

- keep testing OTA's identity model against systems with real server-side authorization rather than only libraries;
- preserve actor/audit evidence and concurrency correctness as first-class product behavior;
- if OTA ever expands from one-owner-per-store to collaborative/shared memory, Letta's organization/access-predicate and optimistic-version patterns are useful design references;
- do not expand to a broad agent runtime merely to gain features that are outside OTA's measured web-chat memory goal.

The higher-value OTA improvements still come from measured weaknesses: end-to-end reader usefulness, memory trigger/write precision, and LongMemEval multi-session/temporal retrieval under a bounded context budget.

## Reproduction

Probe source is frozen at OTA-Memory commit `55f3fc99fa12c3023eafc8861d2d09191e0ba30a`, tree `3db882d997259a4bc5523db243eadb29b2f86f6e`.

Run against the exact pinned Letta checkout:

```bash
python scripts/probe_letta_trust_boundaries.py \
  --letta-root /path/to/letta-0.16.8 \
  --output-json evals/m17_letta_trust_boundaries_probe_v1.json
```

Then validate the frozen comparison bundle:

```bash
python scripts/validate_m17_letta_trust_boundary_comparison.py
```

Machine-readable evidence:

- `evals/m17_letta_trust_boundaries_probe_v1.json`
- `evals/m17_letta_trust_boundary_comparison_receipt_v1.json`

## Scope limits

- No Letta runtime authorization behavior is inferred beyond the inspected source contract.
- No claim is made that the optional OSS secure mode is Letta Cloud's authentication architecture.
- No vulnerability claim is made.
- No retrieval, extraction, answer quality, latency, cost, or user-perceived usefulness is measured here.
- No universal-best or replacement claim follows from this component result.
