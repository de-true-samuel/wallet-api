import re
from typing import Annotated

from fastapi import Depends, Header
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session, sessionmaker

from wallet.core import security
from wallet.core.actor import Actor
from wallet.core.errors import IdempotencyKeyRequired, NotAuthenticated
from wallet.db.session import get_session_factory
from wallet.services import auth_service, authz

_bearer = HTTPBearer(auto_error=False, description="Access token from /v1/auth/login")
_KEY_RE = re.compile(r"^[\x21-\x7e]{1,255}$")  # printable ASCII, no spaces

FactoryDep = Annotated[sessionmaker[Session], Depends(get_session_factory)]


def current_actor(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    factory: FactoryDep,
) -> Actor:
    if creds is None or creds.scheme.lower() != "bearer":
        raise NotAuthenticated()
    user_id = security.decode_access_token(creds.credentials)
    return auth_service.get_actor(factory, user_id)


def admin_actor(actor: Annotated[Actor, Depends(current_actor)]) -> Actor:
    authz.require_admin(actor)
    return actor


def idempotency_key(
    idempotency_key: Annotated[
        str | None, Header(description="Unique per logical request.")
    ] = None,
) -> str:
    if idempotency_key is None or not _KEY_RE.match(idempotency_key):
        raise IdempotencyKeyRequired(
            "Send a unique Idempotency-Key header (1-255 printable ASCII characters)."
        )
    return idempotency_key


ActorDep = Annotated[Actor, Depends(current_actor)]
AdminDep = Annotated[Actor, Depends(admin_actor)]
IdemKeyDep = Annotated[str, Depends(idempotency_key)]
