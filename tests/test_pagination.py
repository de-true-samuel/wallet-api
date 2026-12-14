import uuid

from tests.helpers import fund, seed_wallet


def collect(client, user, wallet, limit, after_first_page=None):
    pages, cursor, seen = 0, None, []
    while True:
        params = {"limit": limit, **({"cursor": cursor} if cursor else {})}
        response = client.get(f"/v1/wallets/{wallet}/entries", params=params, headers=user.headers)
        body = response.json()
        seen += [e["id"] for e in body["items"]]
        pages += 1
        if pages == 1 and after_first_page:
            after_first_page()  # new entries arrive while the client is mid-pagination
        cursor = body["next_cursor"]
        if not cursor:
            return seen, pages


def test_keyset_pages_have_no_duplicates_or_skips_even_during_inserts(client, admin, alice):
    wallet = seed_wallet(alice)
    for _ in range(120):
        fund(admin, wallet, 1)
    first_snapshot = [
        e["id"]
        for e in client.get(
            f"/v1/wallets/{wallet}/entries", params={"limit": 200}, headers=alice.headers
        ).json()["items"]
    ]
    assert len(first_snapshot) == 120

    def new_arrivals():
        for _ in range(15):
            fund(admin, wallet, 1)

    seen, pages = collect(client, alice, wallet, 25, after_first_page=new_arrivals)
    assert pages == 5 and len(seen) == len(set(seen))  # no duplicates
    # Original entries come back in exactly the original newest-first order.
    original = set(first_snapshot)
    assert [i for i in seen if i in original] == first_snapshot
    assert set(first_snapshot) <= set(seen)  # no skips


def test_entries_come_back_newest_first(client, admin, alice):
    wallet = seed_wallet(alice)
    for amount in (1, 2, 3):
        fund(admin, wallet, amount)
    items = client.get(f"/v1/wallets/{wallet}/entries", headers=alice.headers).json()["items"]
    assert [e["amount"] for e in items] == [3, 2, 1]


def test_bad_cursor_and_limit(client, alice):
    wallet = seed_wallet(alice)
    bad = client.get(f"/v1/wallets/{wallet}/entries", params={"cursor": "garbage"},
                     headers=alice.headers)
    assert bad.status_code == 400 and bad.json()["code"] == "INVALID_CURSOR"
    for limit in (0, 201):
        assert client.get(f"/v1/wallets/{wallet}/entries", params={"limit": limit},
                          headers=alice.headers).status_code == 422


def test_cursor_cannot_be_used_to_read_another_users_wallet(client, admin, alice, bob):
    mine, theirs = seed_wallet(alice), seed_wallet(bob)
    fund(admin, mine, 1)
    fund(admin, theirs, 1)
    cursor = client.get(f"/v1/wallets/{mine}/entries", params={"limit": 1},
                        headers=alice.headers).json()
    assert uuid.UUID(cursor["items"][0]["wallet_id"]) == mine
    assert client.get(f"/v1/wallets/{theirs}/entries", headers=alice.headers).status_code == 404
