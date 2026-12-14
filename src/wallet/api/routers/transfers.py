import json
from uuid import UUID

from fastapi import APIRouter, Response

from wallet.api.deps import ActorDep, FactoryDep, IdemKeyDep
from wallet.schemas import TransferIn, TransferOut
from wallet.services import transfer_service
from wallet.services.idempotency import IdempotentResult

router = APIRouter(prefix="/transfers", tags=["transfers"])


def idempotent_response(result: IdempotentResult) -> Response:
    """Replays are byte-for-byte the stored response; only a header marks them.
    JSONB does not preserve key order, so BOTH the first response and replays are rendered
    with sorted keys: that is what makes the two byte-identical."""
    return Response(
        content=json.dumps(result.body, sort_keys=True, separators=(",", ":")),
        status_code=result.status_code,
        media_type="application/problem+json" if result.status_code >= 400 else "application/json",
        headers={"Idempotent-Replayed": "true"} if result.replayed else None,
    )


@router.post("", status_code=201, responses={201: {"model": TransferOut}})
def create_transfer(
    payload: TransferIn, actor: ActorDep, idem_key: IdemKeyDep, factory: FactoryDep
) -> Response:
    return idempotent_response(transfer_service.create_transfer(factory, actor, idem_key, payload))


@router.get("/{transfer_id}", response_model=TransferOut)
def get_transfer(transfer_id: UUID, actor: ActorDep, factory: FactoryDep) -> object:
    return transfer_service.get_transfer(factory, actor, transfer_id)
