# Operational footprint comparison

This result measures one deliberately narrow packaging property: **declared mandatory direct Python package dependencies** at pinned source revisions. It is useful for understanding distribution and maintenance surface; it is not a benchmark of total cost, transitive install size, service topology, latency, feature breadth, retrieval quality, or answer quality.

| Project | Pinned version | Mandatory direct dependencies |
| --- | ---: | ---: |
| This package | current public source | **0** |
| Graphiti OSS | 0.29.3 | **7** |
| Mem0 OSS | 2.0.18 | **8** |
| Letta OSS | 0.16.8 | **69** |

The current package therefore has the smallest declared mandatory direct dependency surface in this pinned comparison, with a gap of seven dependencies to the next-smallest package.

The caveats are material. Mem0 can use embedded/local Qdrant even though its package declares Qdrant and OpenAI-related dependencies. Graphiti supports alternative graph/model clients even though its pinned defaults include Neo4j and OpenAI clients. Letta is a substantially broader stateful-agent/server product and supports both local SQLite-oriented and PostgreSQL-oriented paths. Dependency count alone does not establish that one system is cheaper, easier in every deployment, or higher quality.

`evals/operational_footprint_v1.json` records the pinned repository commits/trees, `pyproject.toml` hashes, dependency counts, and default-surface caveats. `scripts/validate_operational_footprint.py` is offline and public-history-independent: it validates the receipt plus the current public `pyproject.toml` requirement that mandatory `project.dependencies` remain empty. For cross-platform source checkouts, the pyproject identity hash normalizes CRLF/CR line endings to LF before hashing; it does not require a Git checkout or a `-text` override on package metadata. Re-run the external source verification when a pinned competitor revision changes.
