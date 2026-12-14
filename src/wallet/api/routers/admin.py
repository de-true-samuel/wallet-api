from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Response

from wallet.api.deps import AdminDep, FactoryDep, IdemKeyDep
from wallet.api.routers.transfers import idempotent_response
from wallet.schemas import AmountIn, ReconciliationOut, TransferOut, UserOut, UserPage
from wallet.services import auth_service, reconciliation, transfer_service

router = APIRouter(prefix="/admin", tags=["admin"])


@router.post("/wallets/{wallet_id}/deposit", status_code=201,
             responses={201: {"model": TransferOut}})
def deposit(
    wallet_id: UUID, payload: AmountIn, actor: AdminDep, idem_key: IdemKeyDep, factory: FactoryDep
) -> Response:
    return idempotent_response(
        transfer_service.deposit(factory, actor, idem_key, wallet_id, payload)
    )


@router.post("/wallets/{wallet_id}/withdraw", status_code=201,
             responses={201: {"model": TransferOut}})
def withdraw(
    wallet_id: UUID, payload: AmountIn, actor: AdminDep, idem_key: IdemKeyDep, factory: FactoryDep
) -> Response:
    return idempotent_response(
        transfer_service.withdraw(factory, actor, idem_key, wallet_id, payload)
    )


@router.post("/transfers/{transfer_id}/reverse", status_code=201,
             responses={201: {"model": TransferOut}})
def reverse(
    transfer_id: UUID, actor: AdminDep, idem_key: IdemKeyDep, factory: FactoryDep
) -> Response:
    return idempotent_response(
        transfer_service.reverse_transfer(factory, actor, idem_key, transfer_id)
    )


@router.get("/users", response_model=UserPage)
def list_users(
    actor: AdminDep,
    factory: FactoryDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    cursor: str | None = None,
) -> UserPage:
    items, next_cursor = auth_service.list_users(factory, limit=limit, cursor=cursor)
    return UserPage(items=[UserOut.model_validate(u) for u in items], next_cursor=next_cursor)


@router.get("/reconciliation", response_model=ReconciliationOut)
def run_reconciliation(actor: AdminDep, factory: FactoryDep) -> ReconciliationOut:
    return ReconciliationOut(**reconciliation.reconcile(factory).as_dict())
