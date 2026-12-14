import uuid

import pytest

from tests.helpers import (
    balance,
    count,
    rows,
    scalar,
    seed_wallet,
    treasury_balance,
    with_key,
)


def deposit(client, admin, wallet_id, amount, key=None):
    return client.post(
        f"/v1/admin/wallets/{wallet_id}/deposit", json={"amount": amount},
        headers=with_key(admin, key),
    )


def test_deposit_writes_a_transfer_and_two_balanced_entries(client, admin, alice):
    wallet = seed_wallet(alice)
    response = deposit(client, admin, wallet, 100)
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "deposit" and body["amount"] == 100 and body["currency"] == "USD"

    assert balance(wallet) == 100
    assert treasury_balance("USD") == -100  # nothing created from thin air
    assert count("transfers") == 1 and count("ledger_entries") == 2
    entries = rows("SELECT amount, balance_after FROM ledger_entries ORDER BY amount")
    assert [tuple(e) for e in entries] == [(-100, -100), (100, 100)]
    assert scalar("SELECT SUM(amount) FROM ledger_entries") == 0


def test_treasury_is_created_once_per_currency(client, admin, alice):
    usd1, usd2, ngn = seed_wallet(alice), seed_wallet(alice), seed_wallet(alice, "NGN")
    for wallet in (usd1, usd2, ngn):
        deposit(client, admin, wallet, 10)
    assert count("wallets", "is_system AND currency = 'USD'") == 1
    assert count("wallets", "is_system AND currency = 'NGN'") == 1
    assert treasury_balance("USD") == -20 and treasury_balance("NGN") == -10


def test_non_admin_cannot_deposit(client, alice):
    wallet = seed_wallet(alice)
    response = client.post(
        f"/v1/admin/wallets/{wallet}/deposit", json={"amount": 5}, headers=with_key(alice)
    )
    assert response.status_code == 403 and response.json()["code"] == "FORBIDDEN"
    assert balance(wallet) == 0


@pytest.mark.parametrize("amount", [0, -1, 1.5, "10", True, None, 10**16])
def test_bad_amounts_are_rejected(client, admin, alice, amount):
    wallet = seed_wallet(alice)
    response = deposit(client, admin, wallet, amount)
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"
    assert count("transfers") == 0


def test_deposit_to_unknown_wallet_is_404(client, admin):
    assert deposit(client, admin, uuid.uuid4(), 5).status_code == 404


def test_deposit_requires_an_idempotency_key(client, admin, alice):
    wallet = seed_wallet(alice)
    response = client.post(
        f"/v1/admin/wallets/{wallet}/deposit", json={"amount": 5}, headers=admin.headers
    )
    assert response.status_code == 400 and response.json()["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_withdraw_moves_money_back_to_the_treasury(client, admin, alice):
    wallet = seed_wallet(alice, "USD", 100, admin)
    ok = client.post(
        f"/v1/admin/wallets/{wallet}/withdraw", json={"amount": 40}, headers=with_key(admin)
    )
    assert ok.status_code == 201 and ok.json()["kind"] == "withdrawal"
    assert balance(wallet) == 60 and treasury_balance() == -60
    too_much = client.post(
        f"/v1/admin/wallets/{wallet}/withdraw", json={"amount": 61}, headers=with_key(admin)
    )
    assert too_much.status_code == 422 and too_much.json()["code"] == "INSUFFICIENT_FUNDS"
    assert balance(wallet) == 60


def test_reversal_is_a_compensating_transfer_never_an_edit(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    original = client.post(
        "/v1/transfers", json={"from_wallet_id": str(a), "to_wallet_id": str(b), "amount": 30},
        headers=with_key(alice),
    ).json()
    reversed_ = client.post(
        f"/v1/admin/transfers/{original['id']}/reverse", headers=with_key(admin)
    )
    assert reversed_.status_code == 201
    body = reversed_.json()
    assert body["kind"] == "reversal" and body["reverses_transfer_id"] == original["id"]
    assert balance(a) == 100 and balance(b) == 0
    assert count("transfers") == 3  # deposit + transfer + reversal: history only grows

    again = client.post(
        f"/v1/admin/transfers/{original['id']}/reverse", headers=with_key(admin)
    )
    assert again.status_code == 409 and again.json()["code"] == "ALREADY_REVERSED"
    meta = client.post(f"/v1/admin/transfers/{body['id']}/reverse", headers=with_key(admin))
    assert meta.status_code == 422 and meta.json()["code"] == "NOT_REVERSIBLE"
    assert client.post(
        f"/v1/admin/transfers/{uuid.uuid4()}/reverse", headers=with_key(admin)
    ).status_code == 404
