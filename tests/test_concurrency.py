"""The centerpiece. Everything here hits a real Postgres with real parallelism.

(a) parallel debits never overdraw      (b) A->B and B->A never deadlock
(c) one idempotency key x20 = one effect (d) global invariants hold under random load
(+) negative control: remove the lock and the same scenario visibly breaks.
"""

import asyncio
import random
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select

from tests.helpers import (
    balance,
    count,
    new_key,
    scalar,
    seed_user,
    seed_wallet,
    treasury_balance,
    with_key,
)
from wallet.db.models import Wallet
from wallet.db.session import get_session_factory
from wallet.schemas import TransferIn
from wallet.services import auth_service, ledger, reconciliation, transfer_service

pytestmark = pytest.mark.concurrency
DEADLOCKS_SQL = "SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()"


async def post(aclient, user, src, dst, amount, key=None):
    return await aclient.post(
        "/v1/transfers",
        json={"from_wallet_id": str(src), "to_wallet_id": str(dst), "amount": amount},
        headers=with_key(user, key),
    )


def assert_ledger_is_consistent():
    report = reconciliation.reconcile(get_session_factory())
    assert report.ok, report
    assert scalar("SELECT COALESCE(SUM(amount), 0) FROM ledger_entries") == 0
    assert count("wallets", "balance < 0 AND NOT is_system") == 0


# (a) ---------------------------------------------------------------------------------------
async def test_parallel_debits_never_overdraw(aclient, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 1000, admin), seed_wallet(bob)
    amount, attempts = 30, 50
    expected_successes = 1000 // amount  # 33

    responses = await asyncio.gather(
        *[post(aclient, alice, a, b, amount) for _ in range(attempts)]
    )

    codes = Counter(r.status_code for r in responses)
    assert codes[201] == expected_successes, codes
    assert codes[422] == attempts - expected_successes, codes
    assert {r.json()["code"] for r in responses if r.status_code == 422} == {"INSUFFICIENT_FUNDS"}
    assert balance(a) == 1000 - expected_successes * amount == 10
    assert balance(b) == expected_successes * amount
    assert_ledger_is_consistent()


# (b) ---------------------------------------------------------------------------------------
async def test_opposing_transfers_do_not_deadlock(aclient, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 10_000, admin), seed_wallet(bob, "USD", 10_000, admin)
    deadlocks_before = scalar(DEADLOCKS_SQL)

    jobs = []
    for _ in range(40):
        jobs.append(post(aclient, alice, a, b, 10))
        jobs.append(post(aclient, bob, b, a, 10))
    responses = await asyncio.gather(*jobs)

    assert {r.status_code for r in responses} == {201}
    assert (balance(a), balance(b)) == (10_000, 10_000)  # equal flows each way
    time.sleep(1.5)  # pg_stat counters are flushed asynchronously
    deadlocks_after = scalar(DEADLOCKS_SQL)
    assert deadlocks_after == deadlocks_before, "Postgres reported a deadlock: lock ordering broke"
    assert_ledger_is_consistent()


# (c) ---------------------------------------------------------------------------------------
async def test_one_idempotency_key_fired_20_times_makes_one_transfer(aclient, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 500, admin), seed_wallet(bob)
    key = new_key()

    responses = await asyncio.gather(*[post(aclient, alice, a, b, 100, key) for _ in range(20)])

    assert {r.status_code for r in responses} == {201}
    assert len({r.content for r in responses}) == 1  # 20 identical responses
    replays = [r for r in responses if r.headers.get("idempotent-replayed") == "true"]
    assert len(replays) == 19
    assert count("transfers", "kind = 'transfer'") == 1
    assert (balance(a), balance(b)) == (400, 100)
    assert count("idempotency_keys", "key = :k", k=key) == 1
    assert_ledger_is_consistent()


async def test_concurrent_duplicate_of_a_failing_request_is_also_stable(aclient, admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 10, admin), seed_wallet(bob)
    key = new_key()
    responses = await asyncio.gather(*[post(aclient, alice, a, b, 999, key) for _ in range(10)])
    assert {r.status_code for r in responses} == {422}
    assert len({r.content for r in responses}) == 1
    assert count("transfers", "kind = 'transfer'") == 0


# (d) ---------------------------------------------------------------------------------------
async def test_global_invariants_hold_under_random_load(aclient, admin):
    users = [seed_user(f"u{i}") for i in range(5)]
    wallets = [seed_wallet(u, "USD", 1000, admin) for u in users]
    rng = random.Random(1234)

    jobs = []
    for _ in range(200):
        i, j = rng.sample(range(5), 2)
        jobs.append(post(aclient, users[i], wallets[i], wallets[j], rng.randint(1, 400)))
    responses = await asyncio.gather(*jobs)

    codes = Counter(r.status_code for r in responses)
    assert set(codes) <= {201, 422}, codes  # no 5xx, no unexpected error
    assert codes[201] > 0
    assert sum(balance(w) for w in wallets) == 5000  # money is conserved
    assert treasury_balance() == -5000
    assert_ledger_is_consistent()


async def test_simultaneous_refresh_with_one_token_lets_exactly_one_win(aclient):
    seed = seed_user("racer")
    pair = auth_service.login(get_session_factory(), seed.email, seed.password)
    responses = await asyncio.gather(*[
        aclient.post("/v1/auth/refresh", json={"refresh_token": pair.refresh_token})
        for _ in range(2)
    ])
    assert sorted(r.status_code for r in responses) == [200, 401]


# negative control ---------------------------------------------------------------------------
def _hammer(actor, src, dst, amount, workers):
    def one(_):
        try:
            result = transfer_service.create_transfer(
                get_session_factory(), actor, new_key(),
                TransferIn(from_wallet_id=src, to_wallet_id=dst, amount=amount),
            )
            return (result.status_code, result.body.get("code"))
        except Exception as exc:  # noqa: BLE001 - we are classifying outcomes
            return ("crash", type(exc).__name__)

    with ThreadPoolExecutor(workers) as pool:
        return Counter(pool.map(one, range(workers)))


def test_with_the_lock_the_scenario_is_clean(admin, alice, bob):
    a, b = seed_wallet(alice, "USD", 500, admin), seed_wallet(bob)
    outcomes = _hammer(alice.actor, a, b, 100, workers=20)
    assert outcomes == {(201, None): 5, (422, "INSUFFICIENT_FUNDS"): 15}


def test_NEGATIVE_CONTROL_without_the_lock_the_same_scenario_breaks(monkeypatch, admin, alice, bob):
    """Replace lock_wallets with the naive read-check-write and widen the race window.
    Every worker reads balance=500 before anyone writes, so all of them pass the funds check.
    The ledger's own assertion / the CHECK constraint is what stops the overdraft, but the
    clean INSUFFICIENT_FUNDS behaviour is gone: callers see crashes instead."""
    a, b = seed_wallet(alice, "USD", 500, admin), seed_wallet(bob)

    def naive_lock(session, wallet_ids):
        ids = sorted(set(wallet_ids))
        found = session.execute(  # NOTE: no .with_for_update()
            select(Wallet.id, Wallet.owner_id, Wallet.currency, Wallet.balance, Wallet.is_system)
            .where(Wallet.id.in_(ids))
        ).all()
        snapshot = {r.id: ledger.LockedWallet(*r) for r in found}
        time.sleep(0.4)  # everyone reads before anyone writes: the race happens every time
        return snapshot

    monkeypatch.setattr(ledger, "lock_wallets", naive_lock)
    outcomes = _hammer(alice.actor, a, b, 100, workers=20)
    print("without lock:", dict(outcomes))

    clean = {(201, None), (422, "INSUFFICIENT_FUNDS")}
    assert set(outcomes) - clean, f"expected the unlocked version to misbehave, got {outcomes}"
    assert outcomes[("crash", "AssertionError")] + outcomes.get(("crash", "IntegrityError"), 0) > 0
    # The backstops still held: money was never created and no balance went negative.
    assert_ledger_is_consistent()
