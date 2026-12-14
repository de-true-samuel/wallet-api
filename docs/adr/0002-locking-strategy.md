# ADR 0002: `SELECT ... FOR UPDATE` on both wallets, in ascending id order

**Status:** accepted

## Context
Read-check-write on a balance is a race: two requests both read 100, both pass "balance >= 80",
both debit. We need a transfer to be atomic with respect to every other transfer touching
either wallet.

## Decision
* Inside one transaction, `lock_wallets()` runs **one statement**
  `SELECT ... WHERE id IN (a, b) ORDER BY id FOR UPDATE`. Rows are locked in ascending id
  order, so A->B and B->A acquire locks in the same order and **cannot deadlock**.
* Balances are read **only after** the lock is held; ownership/currency (immutable columns) are
  checked *before* locking so a caller can't make us lock wallets they don't own.
* Isolation stays **READ COMMITTED**: after waiting for a lock, the next statement sees the
  committed result, which is exactly what we want. Stronger isolation would add retries for no
  gain here.
* Defense in depth: bounded retry (3 attempts, jittered) on `40P01` deadlock / `40001`
  serialization failure; `CHECK (balance >= 0)`; an assertion that the `UPDATE ... RETURNING`
  balance equals the locked value.
* The test-suite contains a **negative control**: it swaps in a lock-free `lock_wallets` and
  shows the same scenario now crashes instead of returning clean `INSUFFICIENT_FUNDS`.

## Alternatives considered
* **Optimistic version column + retry:** no blocking, but a hot wallet means retry storms and
  every caller must handle conflicts.
* **SERIALIZABLE + retry:** simplest to reason about, but aborts under contention are normal
  and need robust retry plumbing everywhere.
* **Atomic `UPDATE ... SET balance = balance - x WHERE balance >= x`:** very efficient and fine
  for a single-wallet debit; awkward for the two-sided write plus idempotency record + ledger
  rows, and it hides the locking behaviour this project is meant to demonstrate.
* **Advisory locks:** work, but invisible to normal tooling; row locks show up in `pg_locks`.

## Consequences
* (+) Easy to explain and to demonstrate (and to break on purpose).
* (-) Writers to one wallet serialize; throughput on a hot wallet is bounded by commit latency.
