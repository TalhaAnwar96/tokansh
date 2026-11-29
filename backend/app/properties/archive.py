"""Centralized application-level archival policy for property identifiers."""

from collections.abc import Iterable
from uuid import UUID

from app.errors import ApplicationError

ARCHIVED_PROPERTY_IDS = frozenset({
    "f6169750-4676-4e99-887f-2bc5471bd518",
})


def configured_archived_property_ids(value: str | Iterable[str] | None) -> frozenset[str]:
    """Normalize configured canonical IDs and reject malformed policy entries."""
    if value is None:
        return ARCHIVED_PROPERTY_IDS
    values = value.split(",") if isinstance(value, str) else value
    normalized = frozenset(item.strip().lower() for item in values if item and item.strip())
    for property_id in normalized:
        try:
            parsed = UUID(property_id)
        except ValueError:
            parsed = None
        if parsed is None or str(parsed) != property_id:
            raise ValueError("ARCHIVED_PROPERTY_IDS must contain canonical property UUIDs")
    return normalized


def is_archived(property_id: str, configured_ids: str | Iterable[str] | None = None) -> bool:
    ids = (ARCHIVED_PROPERTY_IDS if configured_ids is None
           else configured_archived_property_ids(configured_ids))
    return property_id.lower() in ids


def require_active(property_id: str, configured_ids: str | Iterable[str] | None = None) -> None:
    if is_archived(property_id, configured_ids):
        raise ApplicationError(409, "PROPERTY_ARCHIVED",
                               "This property is archived and unavailable for new active operations.")
