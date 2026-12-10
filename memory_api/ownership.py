"""Single-owner binding for one local OTA-Memory SQLite store."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .adapter_ids import now_iso
from .db import init_db, session

VALID_BINDING_SOURCES = {"configured", "reviewed_migration"}
MAX_OWNER_AGENT_ID = 200


class StoreOwnershipError(RuntimeError):
    """Base error for missing or conflicting store ownership."""


class UnboundMemoryStoreError(StoreOwnershipError):
    """Raised when an unbound store is quarantined from normal use."""


class StoreOwnerMismatchError(StoreOwnershipError):
    """Raised when configured ownership conflicts with the durable binding."""


def normalize_owner_agent_id(value: str) -> str:
    owner = str(value or "").strip()
    if not owner:
        raise ValueError("owner_agent_id must be a non-empty stable logical agent id")
    if len(owner) > MAX_OWNER_AGENT_ID:
        raise ValueError(f"owner_agent_id exceeds {MAX_OWNER_AGENT_ID} characters")
    return owner


def bind_store_owner(
    db_path: str | Path,
    owner_agent_id: str,
    binding_source: str = "configured",
) -> str:
    """Bind an unbound store once, or verify the existing exact owner."""
    owner = normalize_owner_agent_id(owner_agent_id)
    source = str(binding_source or "").strip()
    init_db(db_path)
    if source not in VALID_BINDING_SOURCES:
        raise ValueError("unsupported owner binding source")
    with session(db_path) as conn:
        existing = store_owner_from_conn(conn)
        if existing is None:
            conn.execute(
                """
                INSERT INTO memory_store_binding(
                    singleton, owner_agent_id, binding_source, bound_at
                ) VALUES (1, ?, ?, ?)
                """,
                (owner, source, now_iso()),
            )
            return owner
        if existing != owner:
            raise StoreOwnerMismatchError(
                f"store owner mismatch: bound={existing!r}, configured={owner!r}"
            )
        return existing


def store_owner(db_path: str | Path) -> str | None:
    """Return the durable store owner, or ``None`` for an unbound legacy store."""
    with session(db_path) as conn:
        return store_owner_from_conn(conn)


def store_owner_from_conn(conn: sqlite3.Connection) -> str | None:
    try:
        row = conn.execute(
            "SELECT owner_agent_id FROM memory_store_binding WHERE singleton = 1"
        ).fetchone()
    except sqlite3.OperationalError:
        return None
    if row is None:
        return None
    return str(row["owner_agent_id"])


def require_store_owner(
    db_path: str | Path,
    expected_owner_agent_id: str | None = None,
) -> str:
    """Fail closed for unbound stores and configured-owner mismatches."""
    expected = (
        normalize_owner_agent_id(expected_owner_agent_id)
        if expected_owner_agent_id is not None
        else None
    )
    with session(db_path) as conn:
        owner = require_store_owner_from_conn(conn)
    if expected is not None and owner != expected:
        raise StoreOwnerMismatchError(
            f"store owner mismatch: bound={owner!r}, configured={expected!r}"
        )
    return owner


def store_owner_error(
    db_path: str | Path,
    expected_owner_agent_id: str | None = None,
) -> Exception | None:
    """Return an ownership/storage error without mutating lifecycle state."""
    try:
        require_store_owner(db_path, expected_owner_agent_id)
    except (StoreOwnershipError, sqlite3.Error, OSError) as exc:
        return exc
    return None


def require_store_owner_from_conn(conn: sqlite3.Connection) -> str:
    owner = store_owner_from_conn(conn)
    if owner is None:
        raise UnboundMemoryStoreError(
            "memory store has no trusted owner_agent_id binding; legacy data is quarantined"
        )
    return owner


@contextmanager
def owned_session(
    db_path: str | Path,
    expected_owner_agent_id: str | None = None,
) -> Iterator[sqlite3.Connection]:
    """Open a transaction only after the store has a trusted owner binding."""
    expected = (
        normalize_owner_agent_id(expected_owner_agent_id)
        if expected_owner_agent_id is not None
        else None
    )
    with session(db_path) as conn:
        owner = require_store_owner_from_conn(conn)
        if expected is not None and owner != expected:
            raise StoreOwnerMismatchError(
                f"store owner mismatch: bound={owner!r}, configured={expected!r}"
            )
        yield conn
