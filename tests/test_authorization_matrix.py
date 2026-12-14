"""One row per (endpoint, actor). 404 for foreign resources by design (see README: 403 vs 404)."""

from types import SimpleNamespace

import pytest

from tests.helpers import new_key, seed_user, seed_wallet
from wallet.db.session import get_session_factory
from wallet.schemas import TransferIn
from wallet.services import transfer_service

ACTORS = ["alice", "bob", "carol", "admin", "anon"]


@pytest.fixture
def world(admin, alice, bob, carol):
    wa = seed_wallet(alice, "USD", 1000, admin)
    wb = seed_wallet(bob, "USD", 0, admin)
    result = transfer_service.create_transfer(
        get_session_factory(), alice.actor, new_key(),
        TransferIn(from_wallet_id=wa, to_wallet_id=wb, amount=10),
    )
    users = {"alice": alice, "bob": bob, "carol": carol, "admin": admin}
    return SimpleNamespace(wa=wa, wb=wb, transfer_id=result.body["id"], users=users)


def headers_for(world, actor):
    base = {} if actor == "anon" else dict(world.users[actor].headers)
    base["Idempotency-Key"] = new_key()
    return base


# name -> (callable(client, world, headers), {actor: expected_status})
CASES = {
    "get_wallet": (
        lambda c, w, h: c.get(f"/v1/wallets/{w.wa}", headers=h),
        dict(alice=200, bob=404, carol=404, admin=200, anon=401),
    ),
    "list_entries": (
        lambda c, w, h: c.get(f"/v1/wallets/{w.wa}/entries", headers=h),
        dict(alice=200, bob=404, carol=404, admin=200, anon=401),
    ),
    "transfer_from_alices_wallet": (
        lambda c, w, h: c.post(
            "/v1/transfers",
            json={"from_wallet_id": str(w.wa), "to_wallet_id": str(w.wb), "amount": 1},
            headers=h,
        ),
        dict(alice=201, bob=404, carol=404, admin=404, anon=401),
    ),
    "get_transfer": (
        lambda c, w, h: c.get(f"/v1/transfers/{w.transfer_id}", headers=h),
        dict(alice=200, bob=200, carol=404, admin=200, anon=401),
    ),
    "list_own_wallets": (
        lambda c, w, h: c.get("/v1/wallets", headers=h),
        dict(alice=200, bob=200, carol=200, admin=200, anon=401),
    ),
    "admin_deposit": (
        lambda c, w, h: c.post(f"/v1/admin/wallets/{w.wa}/deposit", json={"amount": 1}, headers=h),
        dict(alice=403, bob=403, carol=403, admin=201, anon=401),
    ),
    "admin_withdraw": (
        lambda c, w, h: c.post(
            f"/v1/admin/wallets/{w.wa}/withdraw", json={"amount": 1}, headers=h
        ),
        dict(alice=403, bob=403, carol=403, admin=201, anon=401),
    ),
    "admin_reverse": (
        lambda c, w, h: c.post(f"/v1/admin/transfers/{w.transfer_id}/reverse", headers=h),
        dict(alice=403, bob=403, carol=403, admin=201, anon=401),
    ),
    "admin_users": (
        lambda c, w, h: c.get("/v1/admin/users", headers=h),
        dict(alice=403, bob=403, carol=403, admin=200, anon=401),
    ),
    "admin_reconciliation": (
        lambda c, w, h: c.get("/v1/admin/reconciliation", headers=h),
        dict(alice=403, bob=403, carol=403, admin=200, anon=401),
    ),
}

MATRIX = [
    (name, actor, status) for name, (_, exp) in CASES.items() for actor, status in exp.items()
]


@pytest.mark.parametrize("name,actor,expected", MATRIX, ids=[f"{n}-{a}" for n, a, _ in MATRIX])
def test_access_matrix(client, world, name, actor, expected):
    call, _ = CASES[name]
    response = call(client, world, headers_for(world, actor))
    assert response.status_code == expected, response.text


def test_matrix_covers_every_actor():
    assert all(set(exp) == set(ACTORS) for _, exp in CASES.values())


def test_foreign_wallet_reads_look_identical_to_missing_ones(client, world, bob):
    import uuid

    foreign = client.get(f"/v1/wallets/{world.wa}", headers=bob.headers)
    missing = client.get(f"/v1/wallets/{uuid.uuid4()}", headers=bob.headers)
    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["code"] == missing.json()["code"]


def test_user_deleted_after_token_issue_is_rejected(client):
    from sqlalchemy import text

    from wallet.db.session import get_engine

    ghost = seed_user("ghost")
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM users"))
    assert client.get("/v1/wallets", headers=ghost.headers).status_code == 401
