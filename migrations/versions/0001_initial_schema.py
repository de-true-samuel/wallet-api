"""users, wallets, transfers, ledger_entries, idempotency_keys, refresh_tokens

Hand-written so every constraint and index is deliberate.
"""

from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE users (
            id            uuid PRIMARY KEY,
            email         text NOT NULL,
            password_hash text NOT NULL,
            role          text NOT NULL DEFAULT 'user',
            created_at    timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_users_email UNIQUE (email),
            CONSTRAINT ck_users_role CHECK (role IN ('user', 'admin'))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE wallets (
            id         uuid PRIMARY KEY,
            owner_id   uuid REFERENCES users (id),
            currency   text NOT NULL,
            balance    bigint NOT NULL DEFAULT 0,
            is_system  boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT ck_wallets_currency_format CHECK (currency ~ '^[A-Z]{3}$'),
            -- Backstop for the application check; only the system treasury may go negative.
            CONSTRAINT ck_wallets_balance_non_negative CHECK (balance >= 0 OR is_system),
            -- Exactly the system wallets have no owner.
            CONSTRAINT ck_wallets_system_has_no_owner CHECK (is_system = (owner_id IS NULL))
        )
        """
    )
    op.execute("CREATE INDEX ix_wallets_owner_id ON wallets (owner_id, created_at, id)")
    # One treasury per currency; also what makes get-or-create race-safe.
    op.execute(
        "CREATE UNIQUE INDEX uq_wallets_system_currency ON wallets (currency) WHERE is_system"
    )

    op.execute(
        """
        CREATE TABLE transfers (
            id                   uuid PRIMARY KEY,
            kind                 text NOT NULL,
            from_wallet_id       uuid NOT NULL REFERENCES wallets (id),
            to_wallet_id         uuid NOT NULL REFERENCES wallets (id),
            amount               bigint NOT NULL,
            currency             text NOT NULL,
            status               text NOT NULL DEFAULT 'completed',
            reverses_transfer_id uuid REFERENCES transfers (id),
            created_by           uuid NOT NULL REFERENCES users (id),
            created_at           timestamptz NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT ck_transfers_kind
                CHECK (kind IN ('transfer', 'deposit', 'withdrawal', 'reversal')),
            CONSTRAINT ck_transfers_amount_positive CHECK (amount > 0),
            CONSTRAINT ck_transfers_status CHECK (status = 'completed'),
            CONSTRAINT ck_transfers_distinct_wallets CHECK (from_wallet_id <> to_wallet_id),
            CONSTRAINT ck_transfers_reversal_link
                CHECK ((kind = 'reversal') = (reverses_transfer_id IS NOT NULL))
        )
        """
    )
    op.execute("CREATE INDEX ix_transfers_from_wallet_id ON transfers (from_wallet_id)")
    op.execute("CREATE INDEX ix_transfers_to_wallet_id ON transfers (to_wallet_id)")
    op.execute(
        "CREATE UNIQUE INDEX uq_transfers_reverses_transfer_id "
        "ON transfers (reverses_transfer_id) WHERE reverses_transfer_id IS NOT NULL"
    )

    op.execute(
        """
        CREATE TABLE ledger_entries (
            id            uuid PRIMARY KEY,
            transfer_id   uuid NOT NULL REFERENCES transfers (id),
            wallet_id     uuid NOT NULL REFERENCES wallets (id),
            amount        bigint NOT NULL,
            balance_after bigint NOT NULL,
            currency      text NOT NULL,
            created_at    timestamptz NOT NULL DEFAULT clock_timestamp(),
            CONSTRAINT ck_ledger_entries_amount_non_zero CHECK (amount <> 0),
            CONSTRAINT uq_ledger_entries_transfer_wallet UNIQUE (transfer_id, wallet_id)
        )
        """
    )
    # Serves keyset pagination: WHERE wallet_id = ? AND (created_at, id) < (?, ?) ORDER BY ... DESC
    op.execute(
        "CREATE INDEX ix_ledger_entries_wallet_history "
        "ON ledger_entries (wallet_id, created_at DESC, id DESC)"
    )

    op.execute(
        """
        CREATE TABLE idempotency_keys (
            id              uuid PRIMARY KEY,
            user_id         uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            key             text NOT NULL,
            endpoint        text NOT NULL,
            request_hash    text NOT NULL,
            response_status integer,
            response_body   jsonb,
            created_at      timestamptz NOT NULL DEFAULT now(),
            expires_at      timestamptz NOT NULL,
            CONSTRAINT uq_idempotency_keys_user_key UNIQUE (user_id, key),
            CONSTRAINT ck_idempotency_keys_key_length CHECK (length(key) BETWEEN 1 AND 255)
        )
        """
    )
    op.execute("CREATE INDEX ix_idempotency_keys_expires_at ON idempotency_keys (expires_at)")

    op.execute(
        """
        CREATE TABLE refresh_tokens (
            id         uuid PRIMARY KEY,
            user_id    uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            family_id  uuid NOT NULL,
            token_hash text NOT NULL,
            expires_at timestamptz NOT NULL,
            used_at    timestamptz,
            revoked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT uq_refresh_tokens_token_hash UNIQUE (token_hash)
        )
        """
    )
    op.execute("CREATE INDEX ix_refresh_tokens_family_id ON refresh_tokens (family_id)")


def downgrade() -> None:
    for table in (
        "refresh_tokens",
        "idempotency_keys",
        "ledger_entries",
        "transfers",
        "wallets",
        "users",
    ):
        op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
