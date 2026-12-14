from tests.helpers import balance, count, scalar, seed_wallet, with_key
from tests.test_transfers import post_transfer


def test_same_key_same_payload_replays_the_identical_response(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    first = post_transfer(client, alice, a, b, 25, "key-1")
    second = post_transfer(client, alice, a, b, 25, "key-1")
    assert first.status_code == second.status_code == 201
    assert first.content == second.content  # byte-for-byte
    assert "idempotent-replayed" not in first.headers
    assert second.headers["idempotent-replayed"] == "true"
    assert count("transfers", "kind = 'transfer'") == 1
    assert (balance(a), balance(b)) == (75, 25)


def test_same_key_different_payload_is_422(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    post_transfer(client, alice, a, b, 25, "key-2")
    clash = post_transfer(client, alice, a, b, 26, "key-2")
    assert clash.status_code == 422 and clash.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert balance(a) == 75


def test_same_key_on_a_different_endpoint_is_also_a_clash(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    post_transfer(client, alice, a, b, 5, "key-3")
    other = client.post(
        "/v1/transfers",
        json={"from_wallet_id": str(a), "to_wallet_id": str(a), "amount": 5},
        headers=with_key(alice, "key-3"),
    )
    assert other.status_code == 422 and other.json()["code"] == "IDEMPOTENCY_KEY_REUSED"

    # Same payload {"amount": 5} on two different endpoints (deposit vs withdraw) must also clash.
    assert (
        client.post(
            f"/v1/admin/wallets/{a}/deposit", json={"amount": 5}, headers=with_key(admin, "adm-1")
        ).status_code
        == 201
    )
    cross = client.post(
        f"/v1/admin/wallets/{a}/withdraw", json={"amount": 5}, headers=with_key(admin, "adm-1")
    )
    assert cross.status_code == 422 and cross.json()["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_business_errors_are_replayed_too(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 10, admin), seed_wallet(bob)
    first = post_transfer(client, alice, a, b, 50, "key-4")
    assert first.status_code == 422
    # Funds arrive afterwards, but the stored outcome for this key is replayed, not re-run.
    client.post(
        f"/v1/admin/wallets/{a}/deposit", json={"amount": 1000}, headers=with_key(admin)
    )
    second = post_transfer(client, alice, a, b, 50, "key-4")
    assert second.status_code == 422 and second.content == first.content
    assert second.headers["idempotent-replayed"] == "true"
    assert count("transfers", "kind = 'transfer'") == 0
    # A fresh key does go through now.
    assert post_transfer(client, alice, a, b, 50, "key-4b").status_code == 201


def test_keys_are_scoped_per_user(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob, "USD", 100, admin)
    assert post_transfer(client, alice, a, b, 10, "shared").status_code == 201
    assert post_transfer(client, bob, b, a, 10, "shared").status_code == 201
    assert count("transfers", "kind = 'transfer'") == 2


def test_missing_or_invalid_key_is_400(client, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    body = {"from_wallet_id": str(a), "to_wallet_id": str(b), "amount": 5}
    missing = client.post("/v1/transfers", json=body, headers=alice.headers)
    assert missing.status_code == 400 and missing.json()["code"] == "IDEMPOTENCY_KEY_REQUIRED"
    spaced = client.post("/v1/transfers", json=body, headers=with_key(alice, "has space"))
    assert spaced.status_code == 400
    assert count("transfers", "kind = 'transfer'") == 0


def test_expired_keys_are_forgotten_and_can_be_purged(client, admin, alice, bob):
    from sqlalchemy import text

    from wallet.db.session import get_engine, get_session_factory
    from wallet.services import idempotency
    from wallet.services.uow import run_use_case

    a, b = seed_wallet(alice, "USD", 100, admin), seed_wallet(bob)
    post_transfer(client, alice, a, b, 10, "old-key")
    with get_engine().begin() as conn:
        conn.execute(text("UPDATE idempotency_keys SET expires_at = now() - interval '1 second'"))
    again = post_transfer(client, alice, a, b, 10, "old-key")
    assert again.status_code == 201 and "idempotent-replayed" not in again.headers
    assert count("transfers", "kind = 'transfer'") == 2

    with get_engine().begin() as conn:
        conn.execute(text("UPDATE idempotency_keys SET expires_at = now() - interval '1 hour'"))
    assert run_use_case(get_session_factory(), idempotency.purge_expired) >= 1
    assert scalar("SELECT COUNT(*) FROM idempotency_keys") == 0
