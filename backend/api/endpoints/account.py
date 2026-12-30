from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query

from api.deps import account_required_dep
from api.exceptions import InvalidFieldsException, NoInputEchoRoute, UnauthorizedException
from api.schemas.account import (
    AccountProfileSchema, AgentStateSchema, AuthResponseSchema, ChangeEmailRequestSchema, ChangeNameRequestSchema,
    ChangePasswordRequestSchema, ConfirmEmailRequestSchema, RegisterRequestSchema, SignInRequestSchema, StreamKeySchema,
)
from api_interface.schemas.auth import TokenIdentitySchema
from app.entities import Account
from app.exceptions import Forbidden, InvalidFields
from app.services import AccountsService, LoginService
from deps import accounts_service_dep, login_service_dep
from infra.connection_manager import ws_connection_manager

router = APIRouter()
settings_router = APIRouter(route_class=NoInputEchoRoute)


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


def _profile(account: Account) -> AccountProfileSchema:
    return AccountProfileSchema(id=account.id, email=account.email, full_name=account.full_name,
                                can_change_email=AccountsService.can_change_email())


@settings_router.get("/account/profile/", tags=["account"], response_model=AccountProfileSchema)
async def profile_endpoint(account: Account = Depends(account_required_dep)):
    return _profile(account)


@settings_router.post("/account/name/", tags=["account"], response_model=AccountProfileSchema)
async def change_name_endpoint(
    data: ChangeNameRequestSchema,
    account: Account = Depends(account_required_dep),
    accounts: AccountsService = Depends(accounts_service_dep),
):
    try:
        await accounts.change_full_name(account, data.full_name)
    except InvalidFields as e:
        raise InvalidFieldsException(e.reasons, e.code)
    return _profile(account)


@settings_router.post("/account/password/", tags=["account"], status_code=204)
async def change_password_endpoint(
    data: ChangePasswordRequestSchema,
    account: Account = Depends(account_required_dep),
    accounts: AccountsService = Depends(accounts_service_dep),
):
    """Other sign-ins and the agent stay signed in. A wrong old password is a 422 of its field, not a 401: the
    session is still good."""
    try:
        await accounts.change_password(account, data.old_password, data.new_password)
    except InvalidFields as e:
        raise InvalidFieldsException(e.reasons, e.code)


@settings_router.post("/account/email/", tags=["account"], status_code=204)
async def change_email_endpoint(
    data: ChangeEmailRequestSchema,
    account: Account = Depends(account_required_dep),
    accounts: AccountsService = Depends(accounts_service_dep),
):
    """Sends a link to the new address; the email changes when it is confirmed. Says nothing about a taken address."""
    try:
        await accounts.request_email_change(account, data.password, data.new_email)
    except InvalidFields as e:
        raise InvalidFieldsException(e.reasons, e.code)


@settings_router.post("/account/email/confirm/", tags=["account"], status_code=204)
async def confirm_email_endpoint(
    data: ConfirmEmailRequestSchema,
    accounts: AccountsService = Depends(accounts_service_dep),
):
    """Called by the page of the link, signed in or not. Every sign-in stays."""
    try:
        await accounts.confirm_email_change(data.token)
    except InvalidFields as e:
        raise InvalidFieldsException(e.reasons, e.code)


router.include_router(settings_router)
