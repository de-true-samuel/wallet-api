"""Defense in depth: attack the database directly with raw SQL and confirm the backstops hold."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from tests.helpers import seed_wallet, treasury_balance
from wallet.db.session import get_engine, get_session_factory
from wallet.services import reconciliation


def run_sql(sql, **params):
    with get_engine().begin() as conn:
        conn.execute(text(sql), params)


def test_database_refuses_a_negative_user_balance(admin, alice):
    wallet = seed_wallet(alice, "USD", 10, admin)
    with pytest.raises(IntegrityError, match="ck_wallets_balance_non_negative"):
        run_sql("UPDATE wallets SET balance = -1 WHERE id = :id", id=wallet)


def test_system_wallet_is_exempt_from_the_non_negative_rule(admin, alice):
    seed_wallet(alice, "USD", 10, admin)
    assert treasury_balance() == -10  # would be impossible without the is_system exemption


@pytest.mark.parametrize(
    "sql",
    [
        "UPDATE ledger_entries SET amount = amount + 1",
        "DELETE FROM ledger_entries",
        "UPDATE transfers SET amount = amount + 1",
        "DELETE FROM transfers",
    ],
)
def test_ledger_and_transfers_are_append_only(admin, alice, sql):
    seed_wallet(alice, "USD", 10, admin)
    with pytest.raises(IntegrityError, match="append-only"):
        run_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO wallets (id, owner_id, currency, is_system) "
        "VALUES (gen_random_uuid(), NULL, 'USD', false)",  # non-system wallet without owner
        "UPDATE wallets SET currency = 'usd'",
        "UPDATE transfers SET status = 'pending'",
    ],
)
def test_other_check_constraints(admin, alice, sql):
    seed_wallet(alice, "USD", 10, admin)
    with pytest.raises(IntegrityError):
        run_sql(sql)


def test_reconciliation_passes_on_a_healthy_ledger(admin, alice, bob):
    a = seed_wallet(alice, "USD", 100, admin)
    seed_wallet(bob, "NGN", 50, admin)
    report = reconciliation.reconcile(get_session_factory())
    assert report.ok and report.total_balance == 0 and report.total_in_circulation == 150
    assert report.wallets_checked == 4 and report.entries_checked == 4
    assert a


def test_reconciliation_catches_a_tampered_balance(admin, alice):
    wallet = seed_wallet(alice, "USD", 100, admin)
    run_sql("UPDATE wallets SET balance = balance + 5 WHERE id = :id", id=wallet)  # allowed by DB
    report = reconciliation.reconcile(get_session_factory())
    assert not report.ok
    assert str(wallet) in {m["id"] for m in report.wallet_mismatches}
    assert report.total_balance == 5


def test_reconciliation_catches_a_tampered_ledger_entry(admin, alice):
    seed_wallet(alice, "USD", 100, admin)
    # Only a privileged operator could do this: temporarily disable the trigger.
    run_sql("ALTER TABLE ledger_entries DISABLE TRIGGER trg_ledger_entries_append_only")
    try:
        run_sql("UPDATE ledger_entries SET amount = amount + 1 WHERE amount > 0")
    finally:
        run_sql("ALTER TABLE ledger_entries ENABLE TRIGGER trg_ledger_entries_append_only")
    report = reconciliation.reconcile(get_session_factory())
    assert not report.ok and report.unbalanced_transfers and report.wallet_mismatches
