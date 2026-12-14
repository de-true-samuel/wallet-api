"""Invariant checks over the whole ledger, run on one REPEATABLE READ snapshot so concurrent
writers can't produce false alarms."""

from dataclasses import asdict, dataclass, field
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from wallet.services.uow import run_use_case

_MISMATCH = text(
    """
    SELECT w.id, w.balance, COALESCE(SUM(e.amount), 0) AS ledger_sum
    FROM wallets w LEFT JOIN ledger_entries e ON e.wallet_id = w.id
    GROUP BY w.id, w.balance
    HAVING w.balance <> COALESCE(SUM(e.amount), 0)
    LIMIT 100
    """
)
_UNBALANCED = text(
    """
    SELECT transfer_id, SUM(amount) AS total
    FROM ledger_entries GROUP BY transfer_id
    HAVING SUM(amount) <> 0 OR COUNT(*) <> 2
    LIMIT 100
    """
)
_CHAIN = text(
    """
    SELECT id, wallet_id, balance_after, running FROM (
        SELECT id, wallet_id, balance_after,
               SUM(amount) OVER (PARTITION BY wallet_id ORDER BY created_at, id) AS running
        FROM ledger_entries
    ) t
    WHERE balance_after <> running
    LIMIT 100
    """
)


@dataclass
class ReconciliationReport:
    ok: bool
    wallets_checked: int
    entries_checked: int
    total_balance: int
    total_in_circulation: int
    wallet_mismatches: list[dict[str, Any]] = field(default_factory=list)
    unbalanced_transfers: list[dict[str, Any]] = field(default_factory=list)
    balance_chain_errors: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _rows(session: Session, stmt: Any) -> list[dict[str, Any]]:
    return [
        {k: (str(v) if k.endswith("id") else int(v)) for k, v in row._mapping.items()}
        for row in session.execute(stmt)
    ]


def _check(session: Session) -> ReconciliationReport:
    session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    mismatches = _rows(session, _MISMATCH)
    unbalanced = _rows(session, _UNBALANCED)
    chain = _rows(session, _CHAIN)
    wallets = int(session.scalar(text("SELECT COUNT(*) FROM wallets")) or 0)
    entries = int(session.scalar(text("SELECT COUNT(*) FROM ledger_entries")) or 0)
    total = int(session.scalar(text("SELECT COALESCE(SUM(balance), 0) FROM wallets")) or 0)
    circulation = int(
        session.scalar(
            text("SELECT COALESCE(SUM(balance), 0) FROM wallets WHERE NOT is_system")
        )
        or 0
    )
    return ReconciliationReport(
        ok=not (mismatches or unbalanced or chain) and total == 0,
        wallets_checked=wallets,
        entries_checked=entries,
        total_balance=total,
        total_in_circulation=circulation,
        wallet_mismatches=mismatches,
        unbalanced_transfers=unbalanced,
        balance_chain_errors=chain,
    )


def reconcile(factory: sessionmaker[Session]) -> ReconciliationReport:
    return run_use_case(factory, _check)
