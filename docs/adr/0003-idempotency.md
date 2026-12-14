# ADR 0003: Idempotency keys stored in Postgres, in the transfer's own transaction

**Status:** accepted

## Context
Clients retry on timeouts. A retried `POST /transfers` must not move money twice, and 20
simultaneous retries must still produce exactly one transfer.

## Decision
* `Idempotency-Key` header is **required** on every money-moving POST. Records live in
  `idempotency_keys`, `UNIQUE (user_id, key)`, with a `sha256` of `method + path + canonical JSON
  body` and the stored status/body.
* The record is written **in the same transaction as the effect**: they commit or roll back
  together, so there is no window where money moved but the key is unknown (or the reverse).
* Algorithm: `INSERT ... ON CONFLICT DO NOTHING RETURNING id`. If we inserted, we own the key and
  run the work inside a `SAVEPOINT`. If it conflicted, the winning transaction has already
  committed (Postgres makes the loser *wait* on the uncommitted unique entry), so we compare
  hashes and replay.
* Same key + different payload (or endpoint) -> **422 `IDEMPOTENCY_KEY_REUSED`**.
* **Success and deterministic business errors are replayed** (e.g. `INSUFFICIENT_FUNDS`): a
  business error rolls back only the savepoint and the key + error response are committed.
  **Unexpected exceptions (5xx) roll back everything including the key**, so they are never
  cached and the client can retry.
* Replays are byte-identical to the first response (sorted-key JSON; JSONB doesn't keep order)
  and carry `Idempotent-Replayed: true`.
* TTL 24h: expired rows are ignored on lookup and removed by `python -m wallet.cli
  purge-idempotency` (run from cron).

## Alternatives considered
* **Redis:** fast, but the key and the effect can't commit atomically; a crash between them
  gives double-spend or a stuck key.
* **Reject concurrent duplicates with 409:** simple, but clients then need their own retry loop.
  Blocking until the first finishes gives callers one stable answer.
* **Per-key row state machine (in_progress/completed):** needed only when the effect isn't in the
  same transaction.

## Consequences
* (+) Exactly-once effect under concurrency, provable with a test.
* (-) A concurrent duplicate holds a connection while it waits for the first to finish.
* (-) Keys are scoped per user, so one user's key can never replay another user's response.
