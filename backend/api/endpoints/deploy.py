import json
import uuid as _uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from api.deps import account_projects_service_dep, agent_connection_dep
from api_interface.schemas.old.deploy import RunDeploySchema, StopDeploySchema
from app.services import ProjectsService
from infra.agent_relay_connection import AgentRelayConnection

router = APIRouter()


class DeployRequest(BaseModel):
    project_id: Optional[str] = None
    deploy_session_id: Optional[str] = None
    env: Optional[str] = None


class StopDeployRequest(BaseModel):
    deploy_session_id: str


@router.post("/deploy/stop", tags=["deploy"])
async def stop_deploy(
    body: StopDeployRequest,
    conn: AgentRelayConnection = Depends(agent_connection_dep),
):
    """Terminate a running deploy process."""
    await conn.request(StopDeploySchema(), session_id=body.deploy_session_id)
    return {"status": "ok"}


@router.post("/deploy/{target}", tags=["deploy"])
async def deploy_target(
    target: str,
    body: DeployRequest = DeployRequest(),
    conn: AgentRelayConnection = Depends(agent_connection_dep),
    projects: ProjectsService = Depends(account_projects_service_dep),
):
    """Stream `d deploy <target>` output as ndjson."""
    root_folder: Optional[str] = None
    if body.project_id:
        try:
            project = await projects.get(body.project_id)
            root_folder = project.relative_path or None
        except Exception:
            pass

    session_id = body.deploy_session_id or str(_uuid.uuid4())

    async def _stream():
        try:
            async for item in conn.stream_request(
                RunDeploySchema(target=target, root_folder=root_folder, env=body.env or "prod"),
                session_id=session_id,
            ):
                yield json.dumps(item) + "\n"
        except Exception as exc:
            yield json.dumps({"type": "error", "content": str(exc)}) + "\n"
        finally:
            yield json.dumps({"type": "done"}) + "\n"

    return StreamingResponse(_stream(), media_type="application/x-ndjson")
