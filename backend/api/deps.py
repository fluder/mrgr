from typing import Optional

from fastapi import Header, Query, Depends, HTTPException

from api.exceptions import UnauthorizedException
from app.entities import Account
from app.exceptions import Forbidden
from app.services import AccountsService, LoginService, ProjectsService, FileEntriesService, DeploymentServicesService
from deps import login_service_dep, projects_repo_dep, file_entries_repo_dep, deployment_services_repo_dep
from infra.repositories import ProjectsRepository, FileEntriesRepository, DeploymentServicesRepository
from infra.agent_relay_connection import AgentRelayConnection
from infra.connection_manager import ws_connection_manager


async def account_required_dep(
    authorization: Optional[str] = Header(default=None),
    token: Optional[str] = Query(default=None),
    login: LoginService = Depends(login_service_dep),
) -> Account:
    raw_token = token or (authorization.replace("Bearer ", "").strip() if authorization else None)
    if not raw_token:
        raise UnauthorizedException(message="Token is not specified")
    try:
        account = await login.authenticate(raw_token)
    except Forbidden:
        account = None
    if not account:
        raise UnauthorizedException(message="Token is invalid")
    return account


async def account_projects_service_dep(
    repo: ProjectsRepository = Depends(projects_repo_dep),
    account: Account = Depends(account_required_dep),
) -> ProjectsService:
    return ProjectsService(repo=repo, account_id=account.id)


async def account_file_entries_service_dep(
    repo: FileEntriesRepository = Depends(file_entries_repo_dep),
    account: Account = Depends(account_required_dep),
) -> FileEntriesService:
    return FileEntriesService(repo=repo, account_id=account.id)


async def account_deployment_services_dep(
    repo: DeploymentServicesRepository = Depends(deployment_services_repo_dep),
    account: Account = Depends(account_required_dep),
) -> DeploymentServicesService:
    return DeploymentServicesService(repo=repo, account_id=account.id)


async def agent_connection_dep(
    account: Account = Depends(account_required_dep),
) -> AgentRelayConnection:
    conn = ws_connection_manager.get_agent(account.id)
    if conn is None:
        raise HTTPException(status_code=503, detail="Agent not connected")
    return conn
