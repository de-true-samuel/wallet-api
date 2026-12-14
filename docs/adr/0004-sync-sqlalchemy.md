# ADR 0004: Synchronous SQLAlchemy + psycopg 3 (deviation from the spec's default)

**Status:** accepted. The spec defaulted to async SQLAlchemy + asyncpg and named sync as the
safe fallback. The execution plan also chose "sync first, async as a late refactor".

* Concurrency semantics (locks, deadlocks, retry) are the subject of this project; threads
  make them easier to reason about and to reproduce than an event loop with lazy-loading traps.
* FastAPI runs sync `def` endpoints in a thread pool, so requests are still genuinely parallel
  and the concurrency tests are real (up to the pool size: 10 + 20 overflow connections).
* The service layer takes a `sessionmaker` and owns the transaction, so moving to
  `AsyncSession` later is a mechanical change confined to `services/` and `db/session.py`; the
  tests are the safety net for that refactor.
