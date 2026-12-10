# Contributing

Thanks for helping improve this local-first memory capability. The public product is intentionally narrower than a general agent runtime, so contributions should preserve the trust boundary and keep new abstractions proportional to measured need.

## Before you start

For a bug fix, small documentation improvement, or focused test, a direct pull request is appropriate once the public repository exists. For a new public operation, persistence behavior, migration, dependency, trust-boundary change, or large architectural feature, open a design issue first so compatibility and security costs can be reviewed before implementation.

Security vulnerabilities belong in the private reporting path described in `SECURITY.md`, not a public issue.

## Development setup

Python 3.11 or newer is required.

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e .
python -m unittest discover -s tests -p "test_*.py"
```

On Windows PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
python -m unittest discover -s tests -p "test_*.py"
```

Before submitting a change, run the focused tests for the touched behavior and the repository quality check. Changes that affect public behavior, persistence, migrations, ownership, lifecycle operations, or release evidence should also pass Standard Validation.

## Compatibility and trust-boundary expectations

Please preserve these defaults unless a reviewed design explicitly changes them:

- the default agent-facing lifecycle is `memory.begin_turn`, `memory.commit_turn`, and `memory.flush_session`;
- trusted host configuration owns `owner_agent_id` and database selection; provider/model payloads must not gain authority to select another owner's store;
- durable writes are explicit candidates or explicit lifecycle actions, not automatic transcript ingestion;
- inactive, forgotten, corrected, or superseded evidence must remain out of normal answer-time context;
- source, boundary, lifecycle, and write-audit provenance should survive normal mutations;
- historical migration bytes are immutable once accepted; do not rewrite them for naming or presentation cleanup;
- compatibility fallbacks should not be removed merely to reduce a scan count. Show the deprecation/migration path and the regression evidence.

See `docs/memory_boundary_policy.md`, `docs/web_chat_lifecycle_contract.md`, and `docs/public_threat_model.md`.

## Tests and evidence

Prefer small tests that prove the contract at the lowest useful layer, plus end-to-end evidence when behavior crosses a trust or persistence boundary. A bug fix should include a regression test when practical.

Benchmark or comparison work should pin exact source/data versions, separate independently reproduced results from vendor-reported numbers, record important negative results, and state scope limits. Do not commit full third-party datasets or model artifacts just because a benchmark uses them. Follow `THIRD_PARTY_NOTICES.md` and reopen redistribution review if the accepted research allowlist or upstream provenance changes.

Never commit credentials, private conversations, production databases, backups, machine-specific runtime state, or other non-public user/estate data. Use synthetic fixtures and minimal reproductions.

## Pull request shape

Keep changes focused. A useful pull request description states:

- what problem is being solved;
- which public contract or behavior changes, if any;
- what was deliberately left unchanged;
- focused validation performed;
- migration, compatibility, privacy, security, dependency, or benchmark implications;
- whether documentation or release notes need follow-up.

Avoid unrelated cleanup in the same change when it makes review or rollback harder.

## Public license and contributor terms

ProofMem is licensed under MIT; see `LICENSE`. A separate contributor-signoff policy (if any) remains a maintainer decision. Before external contributions are accepted, maintainers must publish the applicable contributor terms/signoff policy.

## Community conduct

Participation is governed by `CODE_OF_CONDUCT.md`.
