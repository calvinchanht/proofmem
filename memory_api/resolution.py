"""Conflict-resolution helpers for memory links."""

from __future__ import annotations

from .links import get_memory_link

RESOLUTIONS = {"accept-new", "keep-existing", "supersede-existing", "needs-review"}


def resolution_summary(link: dict[str, object], resolution: str, reason: str, restore_value: str = "") -> str:
    if resolution not in RESOLUTIONS:
        raise ValueError(f"unsupported conflict resolution: {resolution}")
    base = f"Conflict {link['id']} resolved as {resolution}"
    if restore_value:
        base = f"{base} with restore value"
    return f"{base}. Reason: {reason}" if reason else base


def conflict_link(db_path: str, link_id: str) -> dict[str, object]:
    link = get_memory_link(db_path, link_id)
    if not link:
        raise ValueError(f"memory link not found: {link_id}")
    if link["link_type"] != "conflicts_with":
        raise ValueError(f"not a conflict link: {link_id}")
    return link
