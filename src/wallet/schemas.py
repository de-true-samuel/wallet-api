"""Pydantic request/response models. Neutral layer: imported by both services and api."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from wallet.core.money import CURRENCIES, MAX_AMOUNT

# Integer minor units. strict=True rejects 10.5, "10" and true.
Amount = Annotated[
    int,
    Field(strict=True, gt=0, le=MAX_AMOUNT, description="Integer minor units (e.g. cents)."),
]


class StrictIn(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth ---------------------------------------------------------------------------------
class RegisterIn(StrictIn):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class LoginIn(StrictIn):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class RefreshIn(StrictIn):
    refresh_token: str = Field(min_length=1, max_length=512)


class TokenPairOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int = Field(description="Access token lifetime in seconds.")


class UserOut(Out):
    id: UUID
    email: str
    role: str
    created_at: datetime


class UserPage(BaseModel):
    items: list[UserOut]
    next_cursor: str | None = None


# --- wallets / ledger ---------------------------------------------------------------------
class WalletCreateIn(StrictIn):
    currency: str = Field(description="ISO 4217 code, upper case, e.g. USD.")

    @field_validator("currency")
    @classmethod
    def _known_currency(cls, v: str) -> str:
        if v not in CURRENCIES:
            raise ValueError(f"unsupported currency; supported: {', '.join(sorted(CURRENCIES))}")
        return v


class WalletOut(Out):
    id: UUID
    owner_id: UUID | None
    currency: str
    balance: int
    created_at: datetime


class EntryOut(Out):
    id: UUID
    wallet_id: UUID
    transfer_id: UUID
    amount: int
    balance_after: int
    currency: str
    created_at: datetime


class EntryPage(BaseModel):
    items: list[EntryOut]
    next_cursor: str | None = None


# --- transfers ----------------------------------------------------------------------------
class TransferIn(StrictIn):
    from_wallet_id: UUID
    to_wallet_id: UUID
    amount: Amount


class AmountIn(StrictIn):
    amount: Amount


class TransferOut(Out):
    id: UUID
    kind: Literal["transfer", "deposit", "withdrawal", "reversal"]
    from_wallet_id: UUID
    to_wallet_id: UUID
    amount: int
    currency: str
    status: Literal["completed"]
    reverses_transfer_id: UUID | None
    created_at: datetime


# --- admin --------------------------------------------------------------------------------
class ReconciliationOut(BaseModel):
    ok: bool
    wallets_checked: int
    entries_checked: int
    total_balance: int = Field(description="Sum of ALL wallet balances; must be 0.")
    total_in_circulation: int = Field(description="Sum of non-system balances.")
    wallet_mismatches: list[dict[str, Any]]
    unbalanced_transfers: list[dict[str, Any]]
    balance_chain_errors: list[dict[str, Any]]
