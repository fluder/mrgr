from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from api.deps import account_required_dep
from api.exceptions import InvalidFieldsException, UnauthorizedException
from api.schemas.account import RegisterRequestSchema, SignInRequestSchema, AuthResponseSchema, StreamKeySchema, AgentStateSchema
from api_interface.schemas.auth import TokenIdentitySchema
from app.entities import Account
from app.exceptions import Forbidden, InvalidFields
from app.services import AccountsService, LoginService
from deps import accounts_service_dep, login_service_dep
from infra.connection_manager import ws_connection_manager

router = APIRouter()


@router.post("/account/register/", tags=["account"], response_model=AuthResponseSchema)
async def register_endpoint(
    data: RegisterRequestSchema,
    accounts: AccountsService = Depends(accounts_service_dep),
):
    try:
        account = await accounts.register(data.email, data.password, data.full_name)
    except Forbidden as e:
        raise HTTPException(status_code=400, detail=str(e))
    except InvalidFields as e:
        raise InvalidFieldsException(e.reasons)
    id_token = account.generate_token()
    await accounts.save_token(id_token)
    return AuthResponseSchema(
        token=id_token.token,
        id=account.id,
        email=account.email,
        full_name=account.full_name,
    )


@router.post("/account/sign-in/", tags=["account"], response_model=AuthResponseSchema)
async def sign_in_endpoint(
    data: SignInRequestSchema,
    login: LoginService = Depends(login_service_dep),
):
    try:
        account, id_token = await login.perform_login_with_password(data.email, data.password)
    except Forbidden as e:
        raise HTTPException(status_code=401, detail=str(e))
    return AuthResponseSchema(
        token=id_token.token,
        id=account.id,
        email=account.email,
        full_name=account.full_name,
    )


@router.get("/account/token/", tags=["account"], response_model=TokenIdentitySchema)
async def token_identity_endpoint(
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
    login: LoginService = Depends(login_service_dep),
) -> TokenIdentitySchema:
    """Who the token belongs to: lets other services (the notifications service) authenticate users with the
    backend's tokens, revocation included. Always 401 for a missing, invalid or revoked token."""
    raw_token = token or (authorization.replace("Bearer ", "").strip() if authorization else None)
    if not raw_token:
        raise UnauthorizedException(message="Token is not specified")
    try:
        account = await login.authenticate(raw_token)
    except Forbidden:
        account = None
    if not account:
        raise UnauthorizedException(message="Token is invalid")
    return TokenIdentitySchema(account_id=account.id)


@router.get("/account/stream-key/", tags=["account"], response_model=StreamKeySchema)
async def stream_key_endpoint(account: Account = Depends(account_required_dep)) -> StreamKeySchema:
    """The account's media stream key: the agent publishes its streams with it (an RTSP password must
    be short; the account token is too long for it)."""
    key = LoginService.stream_key(account.id)
    if key is None:
        raise HTTPException(status_code=503, detail="Stream keys are not configured")
    return StreamKeySchema(account_id=account.id, key=key)


@router.get("/account/agent/", tags=["account"], response_model=AgentStateSchema)
async def agent_state_endpoint(account: Account = Depends(account_required_dep)):
    """Whether the account has an agent. The client WebSocket says the same when it closes, but
    not every browser passes the close code and reason on."""
    if ws_connection_manager.get_agent(account.id) is not None:
        return AgentStateSchema(state="connected")
    return AgentStateSchema(state="offline" if account.agent_ever_connected else "never")
