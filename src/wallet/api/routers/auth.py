from fastapi import APIRouter, Depends

from wallet.api.deps import FactoryDep
from wallet.api.ratelimit import rate_limit_auth
from wallet.schemas import LoginIn, RefreshIn, RegisterIn, TokenPairOut, UserOut
from wallet.services import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=201)
def register(payload: RegisterIn, factory: FactoryDep) -> object:
    return auth_service.create_user(factory, payload.email, payload.password)


@router.post("/login", response_model=TokenPairOut, dependencies=[Depends(rate_limit_auth)])
def login(payload: LoginIn, factory: FactoryDep) -> TokenPairOut:
    return auth_service.login(factory, payload.email, payload.password)


@router.post("/refresh", response_model=TokenPairOut, dependencies=[Depends(rate_limit_auth)])
def refresh(payload: RefreshIn, factory: FactoryDep) -> TokenPairOut:
    return auth_service.refresh(factory, payload.refresh_token)
