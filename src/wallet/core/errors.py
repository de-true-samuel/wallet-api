"""Domain errors carry a stable machine-readable `code`; they are mapped to RFC 9457
problem+json in exactly one place (wallet.api.errors) and are replayable by idempotency."""

from typing import Any


class DomainError(Exception):
    status_code = 400
    code = "BAD_REQUEST"
    title = "Bad request"

    def __init__(
        self,
        detail: str | None = None,
        *,
        headers: dict[str, str] | None = None,
        **extra: Any,
    ) -> None:
        super().__init__(detail or self.title)
        self.detail = detail or self.title
        self.headers = headers or {}
        self.extra = extra


# --- authentication / authorization -------------------------------------------------------
class NotAuthenticated(DomainError):
    status_code, code, title = 401, "NOT_AUTHENTICATED", "Authentication required"

    def __init__(self, detail: str | None = None, **kw: Any) -> None:
        super().__init__(detail, headers={"WWW-Authenticate": "Bearer"}, **kw)


class InvalidToken(NotAuthenticated):
    code, title = "INVALID_TOKEN", "Invalid access token"


class TokenExpired(NotAuthenticated):
    code, title = "TOKEN_EXPIRED", "Access token expired"


class InvalidCredentials(DomainError):
    status_code, code, title = 401, "INVALID_CREDENTIALS", "Invalid email or password"


class InvalidRefreshToken(DomainError):
    status_code, code, title = 401, "INVALID_REFRESH_TOKEN", "Invalid or expired refresh token"


class RefreshTokenReused(DomainError):
    status_code, code, title = 401, "REFRESH_TOKEN_REUSED", "Refresh token reuse detected"


class Forbidden(DomainError):
    status_code, code, title = 403, "FORBIDDEN", "Forbidden"


class RateLimited(DomainError):
    status_code, code, title = 429, "RATE_LIMITED", "Too many requests"


class EmailAlreadyRegistered(DomainError):
    status_code, code, title = 409, "EMAIL_ALREADY_REGISTERED", "Email already registered"


# --- wallets / transfers ------------------------------------------------------------------
class WalletNotFound(DomainError):
    status_code, code, title = 404, "WALLET_NOT_FOUND", "Wallet not found"


class TransferNotFound(DomainError):
    status_code, code, title = 404, "TRANSFER_NOT_FOUND", "Transfer not found"


class InsufficientFunds(DomainError):
    status_code, code, title = 422, "INSUFFICIENT_FUNDS", "Insufficient funds"


class SameWalletTransfer(DomainError):
    status_code, code, title = 422, "SAME_WALLET", "Source and destination wallets must differ"


class CurrencyMismatch(DomainError):
    status_code, code, title = 422, "CURRENCY_MISMATCH", "Wallet currencies do not match"


class AlreadyReversed(DomainError):
    status_code, code, title = 409, "ALREADY_REVERSED", "Transfer was already reversed"


class NotReversible(DomainError):
    status_code, code, title = 422, "NOT_REVERSIBLE", "A reversal cannot be reversed"


# --- idempotency / pagination -------------------------------------------------------------
class IdempotencyKeyRequired(DomainError):
    status_code, code, title = 400, "IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header required"


class IdempotencyKeyReused(DomainError):
    status_code, code, title = (
        422,
        "IDEMPOTENCY_KEY_REUSED",
        "Idempotency-Key was already used with a different request",
    )


class InvalidCursor(DomainError):
    status_code, code, title = 400, "INVALID_CURSOR", "Invalid pagination cursor"


class ServiceUnavailable(DomainError):
    status_code, code, title = 503, "SERVICE_UNAVAILABLE", "Service unavailable"


def problem_body(
    status: int,
    code: str,
    title: str,
    detail: str | None = None,
    instance: str | None = None,
    **extra: Any,
) -> dict[str, Any]:
    """RFC 9457 problem document with a stable `code` extension member."""
    body: dict[str, Any] = {
        "type": "urn:wallet-api:problem:" + code.lower().replace("_", "-"),
        "title": title,
        "status": status,
        "code": code,
    }
    if detail:
        body["detail"] = detail
    if instance:
        body["instance"] = instance
    body.update(extra)
    return body


def problem_from_error(err: DomainError, instance: str | None = None) -> dict[str, Any]:
    return problem_body(
        err.status_code, err.code, err.title, err.detail, instance=instance, **err.extra
    )
