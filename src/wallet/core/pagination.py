"""Keyset (cursor) pagination on (created_at, id). Cursors are opaque to clients."""

import base64
import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from wallet.core.errors import InvalidCursor


def encode_cursor(created_at: datetime, row_id: UUID) -> str:
    raw = json.dumps([created_at.isoformat(), str(row_id)], separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        created_at_s, id_s = json.loads(base64.urlsafe_b64decode(padded.encode()))
        created_at = datetime.fromisoformat(created_at_s)
        if created_at.tzinfo is None:
            raise ValueError("naive timestamp")
        return created_at, UUID(id_s)
    except (ValueError, TypeError, json.JSONDecodeError):
        raise InvalidCursor() from None


def page_from_rows(rows: Sequence[Any], limit: int) -> tuple[list[Any], str | None]:
    """`rows` was fetched with LIMIT limit+1; returns (items, next_cursor)."""
    items = list(rows[:limit])
    if len(rows) > limit and items:
        last = items[-1]
        return items, encode_cursor(last.created_at, last.id)
    return items, None
