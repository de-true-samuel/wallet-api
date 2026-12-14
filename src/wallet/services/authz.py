"""All authorization decisions live here (role + object-level ownership).

Policy: foreign or unknown resources return 404, not 403, so ids can't be probed.
Admins may READ any user wallet; they can never move money out of a wallet they don't own."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.engine import Row
from sqlalchemy.orm import Session

from wallet.core.actor import Actor
from wallet.core.errors import Forbidden, WalletNotFound
from wallet.db.models import Wallet


def require_admin(actor: Actor) -> None:
    if not actor.is_admin:
        raise Forbidden("Administrator role required.")


def wallet_meta(session: Session, wallet_id: UUID) -> Row | None:
    """Immutable attributes only (owner, currency, system flag) - safe to read without a lock.
    Never read the balance this way."""
    return session.execute(
        select(Wallet.id, Wallet.owner_id, Wallet.currency, Wallet.is_system).where(
            Wallet.id == wallet_id
        )
    ).one_or_none()


def owned_wallet_meta(session: Session, wallet_id: UUID, actor: Actor) -> Row:
    meta = wallet_meta(session, wallet_id)
    if meta is None or meta.is_system or meta.owner_id != actor.id:
        raise WalletNotFound()
    return meta


def get_visible_wallet(session: Session, wallet_id: UUID, actor: Actor) -> Wallet:
    wallet = session.get(Wallet, wallet_id)
    if wallet is None or wallet.is_system:
        raise WalletNotFound()
    if wallet.owner_id == actor.id or actor.is_admin:
        return wallet
    raise WalletNotFound()
