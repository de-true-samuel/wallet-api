import uuid

import pytest

from tests.helpers import balance, count, scalar, seed_wallet, with_key
from wallet.services import ledger


def post_transfer(client, user, src, dst, amount, key=None):
    return client.post(
        "/v1/transfers",
        json={"from_wallet_id": str(src), "to_wallet_id": str(dst), "amount": amount},
        headers=with_key(user, key),
    )


def test_transfer_moves_money_and_records_both_sides(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 1000, admin), seed_wallet(bob)
    response = post_transfer(client, alice, a, b, 300)
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "transfer" and body["status"] == "completed"
    assert (balance(a), balance(b)) == (700, 300)

    entries = client.get(f"/v1/wallets/{a}/entries", headers=alice.headers).json()["items"]
    assert [(e["amount"], e["balance_after"]) for e in entries] == [(-300, 700), (1000, 1000)]
    assert entries[0]["transfer_id"] == body["id"]
    received = client.get(f"/v1/wallets/{b}/entries", headers=bob.headers).json()["items"]
    assert [(e["amount"], e["balance_after"]) for e in received] == [(300, 300)]


def test_sender_recipient_and_admin_can_read_a_transfer_but_strangers_cannot(
    client, admin, alice, bob, carol
):
    a, b = seed_wallet(alice, "USD", 50, admin), seed_wallet(bob)
    transfer_id = post_transfer(client, alice, a, b, 10).json()["id"]
    for who, status in ((alice, 200), (bob, 200), (admin, 200), (carol, 404)):
        got = client.get(f"/v1/transfers/{transfer_id}", headers=who.headers)
        assert got.status_code == status, who.email


def assert_no_side_effects(before_transfers, before_entries):
    assert count("transfers") == before_transfers and count("ledger_entries") == before_entries


def test_insufficient_funds_is_rejected_cleanly(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    t, e = count("transfers"), count("ledger_entries")
    response = post_transfer(client, alice, a, b, 101)
    assert response.status_code == 422 and response.json()["code"] == "INSUFFICIENT_FUNDS"
    assert (balance(a), balance(b)) == (100, 0)
    assert_no_side_effects(t, e)


def test_exact_balance_can_be_sent(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    assert post_transfer(client, alice, a, b, 100).status_code == 201
    assert (balance(a), balance(b)) == (0, 100)


def test_same_wallet_is_rejected(client, admin, alice):
    a = seed_wallet(alice, "USD", 100, admin)
    t, e = count("transfers"), count("ledger_entries")
    response = post_transfer(client, alice, a, a, 10)
    assert response.status_code == 422 and response.json()["code"] == "SAME_WALLET"
    assert_no_side_effects(t, e)


def test_cross_currency_is_rejected(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob, "NGN")
    t, e = count("transfers"), count("ledger_entries")
    response = post_transfer(client, alice, a, b, 10)
    assert response.status_code == 422 and response.json()["code"] == "CURRENCY_MISMATCH"
    assert_no_side_effects(t, e)


@pytest.mark.parametrize("amount", [0, -5, 10.5, "10", True, None, 10**16])
def test_non_positive_or_non_integer_amounts_are_rejected(client, admin, alice, bob, amount):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    t, e = count("transfers"), count("ledger_entries")
    response = post_transfer(client, alice, a, b, amount)
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"
    assert_no_side_effects(t, e)


def test_unknown_destination_is_404(client, admin, alice):
    a = seed_wallet(alice, "USD", 100, admin)
    assert post_transfer(client, alice, a, uuid.uuid4(), 10).status_code == 404
    assert balance(a) == 100


def test_cannot_send_from_someone_elses_wallet(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    response = post_transfer(client, bob, a, b, 10)
    assert response.status_code == 404 and response.json()["code"] == "WALLET_NOT_FOUND"
    assert balance(a) == 100


def test_cannot_send_to_or_from_the_system_treasury(client, admin, alice):
    a = seed_wallet(alice, "USD", 100, admin)
    treasury = scalar("SELECT id FROM wallets WHERE is_system")
    assert post_transfer(client, alice, a, treasury, 10).status_code == 404
    assert post_transfer(client, alice, treasury, a, 10).status_code == 404
    assert balance(a) == 100


def test_failure_midway_leaves_nothing_behind(client, admin, alice, bob, monkeypatch):
    """Atomicity: balances were already UPDATEd when the ledger write blows up."""
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    t, e = count("transfers"), count("ledger_entries")

    def boom(*args, **kwargs):
        raise RuntimeError("simulated crash after balances were updated")

    monkeypatch.setattr(ledger, "_write_entries", boom)
    key = "crash-key-1"
    response = post_transfer(client, alice, a, b, 40, key)
    assert response.status_code == 500 and response.json()["code"] == "INTERNAL_ERROR"
    assert "simulated" not in response.text  # no internals leak
    assert (balance(a), balance(b)) == (100, 0)
    assert_no_side_effects(t, e)
    assert count("idempotency_keys", "key = :k", k=key) == 0  # 5xx is never cached

    monkeypatch.undo()
    retry = post_transfer(client, alice, a, b, 40, key)  # same key now works
    assert retry.status_code == 201 and (balance(a), balance(b)) == (60, 40)
