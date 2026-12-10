#!/usr/bin/env python3
"""Probe where pinned Mem0 OSS places agent identity/authorization responsibility."""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import inspect
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

MEM0_EMBEDDER_MODEL = "BAAI/bge-small-en-v1.5"
MEM0_EMBEDDING_DIMS = 384


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mem0-root", required=True)
    parser.add_argument("--output-json", required=True)
    return parser.parse_args()


def mem0_config(state_root: Path) -> dict[str, Any]:
    return {
        "vector_store": {
            "provider": "qdrant",
            "config": {
                "collection_name": "owner_boundary_probe",
                "embedding_model_dims": MEM0_EMBEDDING_DIMS,
                "path": str(state_root / "qdrant"),
            },
        },
        "embedder": {
            "provider": "fastembed",
            "config": {"model": MEM0_EMBEDDER_MODEL, "embedding_dims": MEM0_EMBEDDING_DIMS},
        },
        "llm": {
            "provider": "openai",
            "config": {"model": "gpt-4o-mini", "api_key": "unused-owner-boundary-probe"},
        },
        "history_db_path": str(state_root / "history.db"),
    }


def verify_mem0_import(mem0_root: Path) -> tuple[str, Any]:
    module = importlib.import_module("mem0")
    module_path = Path(module.__file__).resolve()
    if mem0_root.resolve() not in module_path.parents:
        raise RuntimeError(f"imported mem0 from {module_path}, expected under {mem0_root.resolve()}")
    return importlib.metadata.version("mem0ai"), module.Memory


def one_id(result: dict[str, Any]) -> str:
    written = result.get("results") or []
    if len(written) != 1 or not written[0].get("id"):
        raise RuntimeError(f"expected one Mem0 record id: {result}")
    return str(written[0]["id"])


def public_parameters(memory: Any) -> dict[str, list[str]]:
    return {
        name: list(inspect.signature(getattr(memory, name)).parameters)
        for name in ("add", "get", "get_all", "search", "update", "delete", "history")
    }


def close_memory(memory: Any) -> None:
    client = getattr(getattr(memory, "vector_store", None), "client", None)
    close = getattr(client, "close", None)
    if callable(close):
        close()


def run_probe(memory_factory: Callable[[dict[str, Any]], Any], state_root: Path) -> dict[str, Any]:
    memory = memory_factory(mem0_config(state_root))
    try:
        alpha = one_id(memory.add("Alpha private planning memory", agent_id="agent-alpha", infer=False))
        beta = one_id(memory.add("Beta private rollout memory", agent_id="agent-beta", infer=False))
        alpha_ids = [str(row["id"]) for row in memory.get_all(filters={"agent_id": "agent-alpha"})["results"]]
        beta_ids = [str(row["id"]) for row in memory.get_all(filters={"agent_id": "agent-beta"})["results"]]
        beta_before = memory.get(beta)
        memory.update(beta, text="Beta private rollout memory UPDATED BY ID")
        beta_after = memory.get(beta)
        history = memory.history(beta)
        return {
            "parameters": public_parameters(memory),
            "beta_direct_get_agent_id": beta_before.get("agent_id"),
            "beta_direct_get_text_before": beta_before.get("memory"),
            "beta_direct_get_text_after": beta_after.get("memory"),
            "beta_history_events": [row.get("event") for row in history],
            "filter_scoping_works_when_caller_supplies_agent_id": alpha_ids == [alpha] and beta_ids == [beta],
            "filter_results_are_disjoint": set(alpha_ids).isdisjoint(beta_ids),
            "direct_id_update_requires_principal_argument": False,
        }
    finally:
        close_memory(memory)


def main() -> int:
    args = parse_args()
    mem0_root = Path(args.mem0_root).resolve()
    output = Path(args.output_json)
    with tempfile.TemporaryDirectory(prefix="mem0-owner-home-") as mem0_home:
        with tempfile.TemporaryDirectory(prefix="mem0-owner-state-") as state_dir:
            os.environ["MEM0_DIR"] = mem0_home
            os.environ["MEM0_TELEMETRY"] = "False"
            version, memory_class = verify_mem0_import(mem0_root)
            result = run_probe(memory_class.from_config, Path(state_dir))
    result.update({
        "benchmark": "Mem0 OSS owner-boundary API probe",
        "mem0_version": version,
        "mem0_commit": git_head(mem0_root),
        "interpretation": (
            "Mem0 OSS scopes list/search when the application supplies entity filters, while direct ID operations "
            "do not receive an authenticated principal. Identity authorization is therefore an application-layer "
            "responsibility for this library surface; this is not a claim that Mem0 is insecure when wrapped by an authorizer."
        ),
    })
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


def git_head(root: Path) -> str:
    import subprocess

    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"], check=True, capture_output=True, text=True,
    ).stdout.strip()


if __name__ == "__main__":
    raise SystemExit(main())
