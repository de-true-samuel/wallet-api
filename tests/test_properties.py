"""Stretch goal: Hypothesis checks the ledger invariants over random operation sequences."""

import contextlib

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import text

from tests.helpers import balance, new_key, seed_user, seed_wallet
from wallet.core.errors import DomainError
from wallet.db.session import get_engine, get_session_factory
from wallet.schemas import TransferIn
from wallet.services import reconciliation, transfer_service

operations = st.lists(
    st.tuples(st.integers(0, 3), st.integers(0, 3), st.integers(1, 700)), min_size=1, max_size=25
)


@settings(max_examples=25, deadline=None,
          suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(ops=operations)
def test_random_transfers_preserve_money_and_ledger_invariants(ops):
    with get_engine().begin() as conn:  # fresh state per example (fixtures only run per test)
        conn.execute(text("TRUNCATE users, wallets, transfers, ledger_entries, "
                          "idempotency_keys, refresh_tokens CASCADE"))
    admin = seed_user("admin", admin=True)
    users = [seed_user(f"p{i}") for i in range(4)]
    wallets = [seed_wallet(u, "USD", 1000, admin) for u in users]

    for src, dst, amount in ops:
        with contextlib.suppress(DomainError):
            transfer_service.create_transfer(
                get_session_factory(), users[src].actor, new_key(),
                TransferIn(from_wallet_id=wallets[src], to_wallet_id=wallets[dst], amount=amount),
            )

    assert sum(balance(w) for w in wallets) == 4000
    assert all(balance(w) >= 0 for w in wallets)
    assert reconciliation.reconcile(get_session_factory()).ok
