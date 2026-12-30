from fastapi import Depends
from pymongo import AsyncMongoClient

from infra.repositories import ProjectsRepository, AccountsRepository, AccountIdTokensRepository, FileEntriesRepository, DeploymentServicesRepository, EmailChangesRepository
from app.services import AccountsService, LoginService, DeploymentServicesService
import settings

mongo_client = AsyncMongoClient(
    settings.MONGO_PATH,
    minPoolSize=4,
    maxPoolSize=16,
    replicaSet=settings.MONGO_REPLICA_SET,
)


async def db_dep():
    yield mongo_client


async def accounts_repo_dep(
    db: AsyncMongoClient = Depends(db_dep)
):
    return AccountsRepository(db=getattr(db, settings.MONGO_DB))


async def account_id_tokens_repo_dep(
    db: AsyncMongoClient = Depends(db_dep)
):
    return AccountIdTokensRepository(db=getattr(db, settings.MONGO_DB))


async def email_changes_repo_dep(
    db: AsyncMongoClient = Depends(db_dep)
):
    return EmailChangesRepository(db=getattr(db, settings.MONGO_DB))


async def accounts_service_dep(
    repo: AccountsRepository = Depends(accounts_repo_dep),
    tokens_repo: AccountIdTokensRepository = Depends(account_id_tokens_repo_dep),
    email_changes_repo: EmailChangesRepository = Depends(email_changes_repo_dep),
):
    return AccountsService(repo=repo, tokens_repo=tokens_repo, email_changes_repo=email_changes_repo)


async def login_service_dep(
    accounts: AccountsService = Depends(accounts_service_dep),
):
    return LoginService(accounts=accounts)


async def projects_repo_dep(
    db: AsyncMongoClient = Depends(db_dep)
):
    return ProjectsRepository(db=getattr(db, settings.MONGO_DB))


async def file_entries_repo_dep(
    db: AsyncMongoClient = Depends(db_dep)
):
    return FileEntriesRepository(db=getattr(db, settings.MONGO_DB))


async def deployment_services_repo_dep(
    db: AsyncMongoClient = Depends(db_dep)
):
    return DeploymentServicesRepository(db=getattr(db, settings.MONGO_DB))
