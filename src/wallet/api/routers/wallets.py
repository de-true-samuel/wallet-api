from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query

from wallet.api.deps import ActorDep, FactoryDep
from wallet.schemas import EntryOut, EntryPage, WalletCreateIn, WalletOut
from wallet.services import wallet_service

router = APIRouter(prefix="/wallets", tags=["wallets"])


@router.post("", response_model=WalletOut, status_code=201)
def create_wallet(payload: WalletCreateIn, actor: ActorDep, factory: FactoryDep) -> object:
    return wallet_service.create_wallet(factory, actor, payload.currency)


@router.get("", response_model=list[WalletOut])
def list_wallets(actor: ActorDep, factory: FactoryDep) -> object:
    return wallet_service.list_wallets(factory, actor)


@router.get("/{wallet_id}", response_model=WalletOut)
def get_wallet(wallet_id: UUID, actor: ActorDep, factory: FactoryDep) -> object:
    return wallet_service.get_wallet(factory, actor, wallet_id)


@router.get("/{wallet_id}/entries", response_model=EntryPage)
def list_entries(
    wallet_id: UUID,
    actor: ActorDep,
    factory: FactoryDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> EntryPage:
    items, next_cursor = wallet_service.list_entries(
        factory, actor, wallet_id, limit=limit, cursor=cursor
    )
    return EntryPage(items=[EntryOut.model_validate(i) for i in items], next_cursor=next_cursor)
