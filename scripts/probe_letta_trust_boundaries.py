#!/usr/bin/env python3
"""Probe pinned Letta OSS identity, block-scope, and lifecycle-history source contracts.

This is a source-contract probe. It does not launch Letta, PostgreSQL, an LLM, or a
sandbox. The caller supplies an exact pinned Letta checkout; the resulting artifact
records commit/tree/version plus hashes of every inspected source file.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import subprocess
import tomllib
from pathlib import Path
from typing import Any

DEPENDENCIES_REL = Path("letta/server/rest_api/dependencies.py")
USER_MANAGER_REL = Path("letta/services/user_manager.py")
PASSWORD_REL = Path("letta/server/rest_api/middleware/check_password.py")
APP_REL = Path("letta/server/rest_api/app.py")
BLOCKS_ROUTER_REL = Path("letta/server/rest_api/routers/v1/blocks.py")
BLOCK_MANAGER_REL = Path("letta/services/block_manager.py")
SQLALCHEMY_BASE_REL = Path("letta/orm/sqlalchemy_base.py")
BLOCK_REL = Path("letta/orm/block.py")
BLOCK_HISTORY_REL = Path("letta/orm/block_history.py")
PROJECT_REL = Path("pyproject.toml")

ROUTE_NAMES = ("list_blocks", "create_block", "modify_block", "delete_block", "retrieve_block")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--letta-root", required=True)
    parser.add_argument("--output-json", required=True)
    return parser.parse_args()


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def git_value(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def load_tree(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def find_function(tree: ast.AST, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise ValueError(f"function not found: {name}")


def function_source(path: Path, name: str) -> str:
    text = path.read_text(encoding="utf-8")
    node = find_function(ast.parse(text, filename=str(path)), name)
    lines = text.splitlines()
    return "\n".join(lines[node.lineno - 1 : node.end_lineno])


def function_parameters(path: Path, name: str) -> list[str]:
    node = find_function(load_tree(path), name)
    ordered = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
    return [item.arg for item in ordered if item.arg not in {"self", "cls"}]


def class_fields(path: Path, name: str) -> list[str]:
    tree = load_tree(path)
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == name:
            fields = []
            for child in node.body:
                if isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                    fields.append(child.target.id)
            return sorted(fields)
    raise ValueError(f"class not found: {name}")


def production_checkpoint_calls(root: Path) -> list[str]:
    hits: list[str] = []
    for path in sorted((root / "letta").rglob("*.py")):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            stripped = line.strip()
            if "checkpoint_block_async(" not in line:
                continue
            if stripped.startswith("async def checkpoint_block_async("):
                continue
            hits.append(f"{path.relative_to(root)}:{number}:{stripped}")
    return hits


def identity_surface(root: Path) -> dict[str, Any]:
    dependencies = (root / DEPENDENCIES_REL).read_text(encoding="utf-8")
    get_headers = function_source(root / DEPENDENCIES_REL, "get_headers")
    get_actor = function_source(root / USER_MANAGER_REL, "get_actor_or_default_async")
    check_password = function_source(root / PASSWORD_REL, "dispatch")
    app_text = (root / APP_REL).read_text(encoding="utf-8")
    router_path = root / BLOCKS_ROUTER_REL
    routes = {name: function_source(router_path, name) for name in ROUTE_NAMES}

    return {
        "get_headers_parameters": function_parameters(root / DEPENDENCIES_REL, "get_headers"),
        "rest_accepts_user_id_header_as_actor_id": 'alias="user_id"' in get_headers and "actor_id" in get_headers,
        "actor_lookup_uses_requested_actor_or_default": (
            "target_id = actor_id or self.DEFAULT_USER_ID" in get_actor
            and "get_actor_by_id_async(target_id)" in get_actor
        ),
        "block_routes_derive_actor_from_header": {
            name: "get_actor_or_default_async(actor_id=headers.actor_id)" in source
            for name, source in routes.items()
        },
        "all_block_routes_derive_actor_from_header": all(
            "get_actor_or_default_async(actor_id=headers.actor_id)" in source for source in routes.values()
        ),
        "secure_mode_is_optional": (
            'os.getenv("LETTA_SERVER_SECURE") == "true"' in app_text
            and "CheckPasswordMiddleware" in app_text
        ),
        "secure_mode_uses_single_server_password": (
            'Authorization") == f"Bearer {self.password}"' in check_password
            and 'X-BARE-PASSWORD") == f"password {self.password}"' in check_password
        ),
        "secure_mode_source_binds_password_to_actor_id": (
            "actor_id" in check_password or "user_id" in check_password
        ),
        "source_mentions_actor_header_definition": "actor_id: Optional[str]" in dependencies,
    }


def organization_scope(root: Path) -> dict[str, Any]:
    manager = root / BLOCK_MANAGER_REL
    create_source = function_source(manager, "create_or_update_block_async")
    update_source = function_source(manager, "update_block_async")
    delete_source = function_source(manager, "delete_block_async")
    list_source = function_source(manager, "get_blocks_async")
    get_source = function_source(manager, "get_block_by_id_async")
    access_source = function_source(root / SQLALCHEMY_BASE_REL, "apply_access_predicate")

    return {
        "create_assigns_actor_organization": "organization_id=actor.organization_id" in create_source,
        "update_reads_block_with_actor": "BlockModel.read_async" in update_source and "actor=actor" in update_source,
        "delete_reads_block_with_actor": "BlockModel.read_async" in delete_source and "actor=actor" in delete_source,
        "retrieve_reads_block_with_actor": "BlockModel.read_async" in get_source and "actor=actor" in get_source,
        "list_applies_organization_access_predicate": (
            "BlockModel.apply_access_predicate" in list_source and "AccessType.ORGANIZATION" in list_source
        ),
        "list_explicitly_filters_actor_organization": "BlockModel.organization_id == actor.organization_id" in list_source,
        "organization_access_predicate_uses_actor_organization": (
            'getattr(actor, "organization_id", None)' in access_source
            and "query.where(cls.organization_id == org_id)" in access_source
        ),
    }


def lifecycle_history_surface(root: Path) -> dict[str, Any]:
    manager = root / BLOCK_MANAGER_REL
    checkpoint_source = function_source(manager, "checkpoint_block_async")
    update_source = function_source(manager, "update_block_async")
    delete_source = function_source(manager, "delete_block_async")
    history_text = (root / BLOCK_HISTORY_REL).read_text(encoding="utf-8")
    history_fields = class_fields(root / BLOCK_HISTORY_REL, "BlockHistory")
    block_fields = class_fields(root / BLOCK_REL, "Block")
    calls = production_checkpoint_calls(root)

    return {
        "block_fields": block_fields,
        "block_history_fields": history_fields,
        "checkpoint_is_explicit_service_method": "Create a new checkpoint" in checkpoint_source,
        "normal_update_calls_checkpoint": "checkpoint_block_async" in update_source,
        "production_checkpoint_call_sites": calls,
        "production_checkpoint_call_site_count": len(calls),
        "history_records_actor_type_and_id": all(value in history_fields for value in ("actor_type", "actor_id")),
        "history_records_block_metadata": "metadata_" in history_fields,
        "history_has_typed_deactivation_status": any(
            value in history_fields for value in ("review_status", "status", "is_active", "inactive_at")
        ),
        "history_has_typed_lifecycle_link": any(
            value in history_fields for value in ("link_type", "supersedes", "corrects", "forgets")
        ),
        "history_foreign_key_cascades_on_block_delete": (
            'ForeignKey("block.id", ondelete="CASCADE")' in history_text
        ),
        "history_comment_says_deleted_with_block": "History deleted if Block is deleted" in history_text,
        "block_delete_is_hard_delete": "hard_delete_async" in delete_source,
        "block_delete_preserves_history_tombstone": False,
    }


def source_hashes(root: Path) -> dict[str, str]:
    paths = (
        DEPENDENCIES_REL,
        USER_MANAGER_REL,
        PASSWORD_REL,
        APP_REL,
        BLOCKS_ROUTER_REL,
        BLOCK_MANAGER_REL,
        SQLALCHEMY_BASE_REL,
        BLOCK_REL,
        BLOCK_HISTORY_REL,
        PROJECT_REL,
    )
    return {str(path): sha256(root / path) for path in paths}


def build_probe(root: Path) -> dict[str, Any]:
    root = root.resolve()
    project = tomllib.loads((root / PROJECT_REL).read_text(encoding="utf-8"))
    return {
        "benchmark": "Letta OSS REST identity, organization scope, and lifecycle-history source-contract probe",
        "letta": {
            "commit": git_value(root, "rev-parse", "HEAD"),
            "tree": git_value(root, "rev-parse", "HEAD^{tree}"),
            "version": str(project["project"]["version"]),
        },
        "rest_identity": identity_surface(root),
        "organization_scope": organization_scope(root),
        "lifecycle_history": lifecycle_history_surface(root),
        "sources": source_hashes(root),
    }


def main() -> int:
    args = parse_args()
    result = build_probe(Path(args.letta_root))
    output = Path(args.output_json)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
