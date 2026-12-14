import uuid

import pytest

from tests.helpers import seed_wallet


def test_create_and_fetch_wallet(client, alice):
    created = client.post("/v1/wallets", json={"currency": "USD"}, headers=alice.headers)
    assert created.status_code == 201
    body = created.json()
    assert body["currency"] == "USD" and body["balance"] == 0
    assert body["owner_id"] == str(alice.actor.id)
    fetched = client.get(f"/v1/wallets/{body['id']}", headers=alice.headers)
    assert fetched.status_code == 200 and fetched.json() == body


@pytest.mark.parametrize("currency", ["usd", "XXX", "US", "", "USDX"])
def test_invalid_currency_is_422(client, alice, currency):
    response = client.post("/v1/wallets", json={"currency": currency}, headers=alice.headers)
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"


def test_a_user_can_hold_many_wallets_in_different_currencies(client, alice):
    for currency in ("USD", "NGN", "EUR"):
        client.post("/v1/wallets", json={"currency": currency}, headers=alice.headers)
    listed = client.get("/v1/wallets", headers=alice.headers).json()
    assert [w["currency"] for w in listed] == ["USD", "NGN", "EUR"]


def test_list_shows_only_my_wallets(client, alice, bob):
    seed_wallet(alice)
    seed_wallet(bob)
    assert len(client.get("/v1/wallets", headers=alice.headers).json()) == 1


def test_unknown_wallet_is_404_and_bad_uuid_is_422(client, alice):
    assert client.get(f"/v1/wallets/{uuid.uuid4()}", headers=alice.headers).status_code == 404
    assert client.get("/v1/wallets/not-a-uuid", headers=alice.headers).status_code == 422


def test_wallet_ids_are_uuid7(client, alice):
    created = client.post("/v1/wallets", json={"currency": "USD"}, headers=alice.headers)
    assert uuid.UUID(created.json()["id"]).version == 7
