# ADR 0001: Double-entry-lite ledger with a cached, verified balance

**Status:** accepted

## Context
Money must never be created or destroyed by a bug, and "how did this balance get here?" must
always be answerable. We need fast balance reads and a way to *prove* the numbers are right.

## Decision
* **Money** is `BIGINT` minor units plus an ISO currency code. No floats, no rounding.
* Every money movement is a `transfers` row (the business event) plus exactly two
  `ledger_entries` rows (`-amount` on the source, `+amount` on the destination) that sum to zero.
* Deposits and withdrawals are transfers against a per-currency **system treasury wallet**
  (the only wallet allowed to go negative: `CHECK (balance >= 0 OR is_system)`), so *every*
  movement has two sides and `SUM(all balances) = 0` is a global invariant.
* `wallets.balance` is a **cached** column updated in the same transaction. Each entry also
  stores `balance_after`. `reconciliation.reconcile()` verifies, on one REPEATABLE READ
  snapshot: `balance == SUM(entries)` per wallet, each transfer's entries sum to 0, every
  `balance_after` equals the running sum, and total balance is 0.
* `ledger_entries` and `transfers` are **append-only**, enforced by a trigger (`0002`).
  Corrections are compensating transfers (`kind = 'reversal'`, unique per original).
* Negative balances are blocked twice: an application check under lock, and a `CHECK` backstop.

## Alternatives considered
* **Derived-only balance (`SUM` on read):** always correct, but O(entries) per read and nothing
  to lock on. Rejected; we keep the sum as the *verifier* instead.
* **Cached-only balance:** fast, but a bug silently corrupts money with no way to detect it.
* **Single-entry signed rows:** simpler, but a deposit has only one side, so the "total money is
  constant" invariant disappears.
* **Full double-entry with accounts/chart of accounts:** correct but out of scope (no fees/FX).

## Consequences
* (+) Corruption is detectable (`make reconcile`, `GET /v1/admin/reconciliation`).
* (+) History is immutable and auditable.
* (-) The treasury row is a **hot row**: all deposits in one currency serialize on it. Fine for
  this scope; sharding the treasury (N rows per currency) is the known scale-up path.
* (-) `created_at` ordering relies on `clock_timestamp()` taken *after* the wallet lock, which
  makes per-wallet history monotonic (see keyset pagination in the README).
