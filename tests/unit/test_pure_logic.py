"""No database needed: ids, cursors, request hashing, money."""

import time
from datetime import UTC, datetime

import pytest

from wallet.core.errors import InvalidCursor
from wallet.core.ids import uuid7
from wallet.core.money import CURRENCIES, MAX_AMOUNT
from wallet.core.pagination import decode_cursor, encode_cursor, page_from_rows
from wallet.services.hashing import request_hash


def test_uuid7_is_version_7_and_time_ordered():
    first = uuid7()
    time.sleep(0.005)
    second = uuid7()
    assert first.version == 7 and second.version == 7
    assert first < second


def test_cursor_round_trip_keeps_microseconds():
    created = datetime(2026, 10, 26, 12, 30, 45, 123456, tzinfo=UTC)
    row_id = uuid7()
    assert decode_cursor(encode_cursor(created, row_id)) == (created, row_id)


@pytest.mark.parametrize("bad", ["", "!!!", "e30", "W10", "bm90LWpzb24"])
def test_bad_cursor_is_rejected(bad):
    with pytest.raises(InvalidCursor):
        decode_cursor(bad)


def test_naive_timestamp_cursor_is_rejected():
    import base64
    import json

    raw = json.dumps(["2026-01-01T00:00:00", str(uuid7())]).encode()
    with pytest.raises(InvalidCursor):
        decode_cursor(base64.urlsafe_b64encode(raw).decode())


def test_page_from_rows_uses_limit_plus_one_probe():
    class Row:
        def __init__(self):
            self.created_at = datetime.now(UTC)
            self.id = uuid7()

    rows = [Row() for _ in range(4)]
    items, nxt = page_from_rows(rows, 3)
    assert len(items) == 3 and nxt is not None
    items, nxt = page_from_rows(rows[:3], 3)
    assert len(items) == 3 and nxt is None


def test_request_hash_ignores_key_order_but_not_values_or_endpoint():
    a = request_hash("POST /x", {"from": "1", "to": "2", "amount": 5})
    assert a == request_hash("POST /x", {"amount": 5, "to": "2", "from": "1"})
    assert a != request_hash("POST /x", {"from": "1", "to": "2", "amount": 6})
    assert a != request_hash("POST /y", {"from": "1", "to": "2", "amount": 5})


def test_money_constants_are_sane():
    assert CURRENCIES["USD"] == 2 and CURRENCIES["JPY"] == 0
    assert MAX_AMOUNT * 1000 < 2**63  # thousands of max-size entries can't overflow BIGINT
