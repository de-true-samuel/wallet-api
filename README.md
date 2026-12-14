# Wallet & Transactions API

A small money-movement service built to be *defensible under questioning*: a double-entry ledger,
row-level locking, Postgres-backed idempotency keys, object-level authorization, and a test-suite
whose centerpiece is **proof that it stays correct under concurrency**.

FastAPI · SQLAlchemy 2.0 (sync) · PostgreSQL 16 · Alembic · PyJWT + argon2id · structlog · pytest

---

## Quickstart

```bash
cp .env.example .env              # then set a real JWT_SECRET
uv lock                           # first time only: generates uv.lock; commit it
make up                           # postgres + api (runs migrations); docs at http://localhost:8000/docs
make admin EMAIL=ops@wallets.dev PASSWORD='a-long-passphrase'
make demo                         # concurrent transfers + reconciliation report
```

Tests need only Postgres (the compose file also creates the `wallet_test` database):

```bash
docker compose up -d postgres
uv sync
make test            # or: uv run pytest -m concurrency -v -s
make lint typecheck
```

The test suite refuses to run unless the database name ends in `_test`.

## Architecture

```mermaid
flowchart LR
  C[Client] -->|HTTP + JWT| API
  subgraph App
    API["api/ (routers, deps, problem+json)"] --> SVC["services/ (use-cases, 1 tx each)"]
    SVC --> DB["db/ (models, session)"]
    API -.-> SCH[schemas.py]
    SVC -.-> SCH
    SVC --> CORE["core/ (config, security, errors)"]
  end
  DB -->|psycopg 3| PG[(PostgreSQL)]
  PG --- T["CHECK + append-only triggers"]
```

Import rule: **outer layers may import inner ones, never the reverse**
(`api -> services -> db -> core`; `schemas` is a neutral layer both may use).
Routers are thin. Each service function is one use-case and owns exactly one DB transaction
(`services/uow.py`). Only `services/ledger.py` can change a balance.

## Endpoints (all under `/v1` except health)

| Method & path | Who | Notes |
|---|---|---|
| `GET /health`, `GET /health/db` | anyone | `/health/db` returns 503 problem+json if the DB is down |
| `POST /auth/register` · `/auth/login` · `/auth/refresh` | anyone | login/refresh rate-limited; refresh tokens rotate |
| `POST /wallets` · `GET /wallets` · `GET /wallets/{id}` | user | many wallets per user, one currency each |
| `GET /wallets/{id}/entries?limit&cursor` | owner / admin | keyset pagination, newest first |
| `POST /transfers` | owner of source wallet | **`Idempotency-Key` required** |
| `GET /transfers/{id}` | sender, recipient, admin | |
| `POST /admin/wallets/{id}/deposit` · `/withdraw` | admin | against the per-currency system treasury; key required |
| `POST /admin/transfers/{id}/reverse` | admin | compensating transfer, never an edit; key required |
| `GET /admin/users` · `GET /admin/reconciliation` | admin | |

Amounts are **integer minor units** (`{"amount": 1050}` = 10.50 USD); floats, strings and
booleans are rejected. Errors are RFC 9457 `application/problem+json` with a stable `code`:
`INSUFFICIENT_FUNDS`, `CURRENCY_MISMATCH`, `SAME_WALLET`, `WALLET_NOT_FOUND`, `FORBIDDEN`,
`IDEMPOTENCY_KEY_REQUIRED`, `IDEMPOTENCY_KEY_REUSED`, `VALIDATION_ERROR`, `TOKEN_EXPIRED`, ...

## Decisions that matter most

| Topic | Decision | Why / where |
|---|---|---|
| Locking | `SELECT ... FOR UPDATE` on both wallets, ascending id order | [ADR 0002](docs/adr/0002-locking-strategy.md) |
| Balance | cached column + `balance_after` + reconciliation | [ADR 0001](docs/adr/0001-ledger-design.md) |
| Idempotency | Postgres, same transaction, `UNIQUE(user_id, key)` | [ADR 0003](docs/adr/0003-idempotency.md) |
| Authorization | role **and** object ownership, centralized in `services/authz.py` | tested as a matrix |
| Sync vs async | sync SQLAlchemy (deviation from spec default) | [ADR 0004](docs/adr/0004-sync-sqlalchemy.md) |

**403 vs 404:** unknown *and* foreign resources both return **404** (so ids can't be probed);
**403** is used only when the *endpoint* is role-restricted (admin routes). Admins may read any
user wallet but can never move money out of one they don't own.

## Concurrency proof

`tests/test_concurrency.py` runs against real Postgres with real parallelism:

| Scenario | Assertion |
|---|---|
| (a) 50 parallel debits of 30 from a wallet holding 1000 | exactly 33 succeed, 17 get `INSUFFICIENT_FUNDS`, balance 10, never negative |
| (b) 40 x A->B racing 40 x B->A | all succeed, balances unchanged, `pg_stat_database.deadlocks` did not increase |
| (c) one idempotency key fired 20x concurrently | 20 identical responses, 19 marked replayed, exactly one transfer |
| (d) 200 random transfers across 5 wallets | no 5xx, money conserved, reconciliation passes |
| negative control | with `lock_wallets` replaced by a lock-free read-check-write and a widened race window, the same scenario **crashes** instead of returning clean rejections |

Reproduce, then paste your own output here:

```bash
uv run pytest -m concurrency -v -s
```

```text
tests/test_concurrency.py::test_parallel_debits_never_overdraw PASSED
tests/test_concurrency.py::test_opposing_transfers_do_not_deadlock PASSED
tests/test_concurrency.py::test_one_idempotency_key_fired_20_times_makes_one_transfer PASSED
tests/test_concurrency.py::test_concurrent_duplicate_of_a_failing_request_is_also_stable PASSED
tests/test_concurrency.py::test_global_invariants_hold_under_random_load PASSED
tests/test_concurrency.py::test_simultaneous_refresh_with_one_token_lets_exactly_one_win PASSED
tests/test_concurrency.py::test_with_the_lock_the_scenario_is_clean PASSED
tests/test_concurrency.py::test_NEGATIVE_CONTROL_without_the_lock_the_same_scenario_breaks without lock: {('crash', 'AssertionError'): 19, (201, None): 1}
PASSED
8 passed, 153 deselected in 21.35s
```

`make demo` runs the same scenarios against the live API and prints the reconciliation report.

## Project layout

```
src/wallet/   core/ (config, security, errors)  db/ (models, session)
              services/ (ledger, idempotency, transfer/auth/wallet, reconciliation, authz, uow)
              api/ (routers, deps, errors, middleware, ratelimit)  main.py  cli.py
migrations/   0001 schema (hand-written)  0002 append-only triggers
tests/        unit/ + functional + test_concurrency.py + test_properties.py (Hypothesis)
docs/adr/     4 ADRs        scripts/demo.py        .github/workflows/ci.yml
```

## Known limitations / next steps

* Rate limiting is in-memory per process; use a shared store behind several replicas.
* All deposits in one currency serialize on that currency's treasury row (documented hot row).
* Not implemented (out of scope per the spec): FX, fees, holds/authorizations, KYC, webhooks.
  Natural follow-ups: holds (reserved vs available), a transactional outbox, a Locust load test,
  an async SQLAlchemy migration.
* Observability is structured logs only (request id on every line; idempotency key on transfer
  logs; bodies, passwords and tokens are never logged). Metrics/tracing are skipped in v1.
