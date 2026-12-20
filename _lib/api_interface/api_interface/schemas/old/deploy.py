from typing import Literal, Optional

from pydantic import BaseModel


class StopDeploySchema(BaseModel):
    type: Literal["stop_deploy"] = "stop_deploy"


class RunDeploySchema(BaseModel):
    type: Literal["run_deploy"] = "run_deploy"
    target: str
    root_folder: Optional[str] = None
    env: str = "prod"


class DeploymentUpdateEventSchema(BaseModel):
    type: Literal["deployment_update"] = "deployment_update"
    name: str
    environment: str
    status: str


class DeployLogEventSchema(BaseModel):
    type: Literal["deploy_log"] = "deploy_log"
    content: str


class GetDeployStatusSchema(BaseModel):
    type: Literal["get_deploy_status"] = "get_deploy_status"


class DeployStatusSchema(BaseModel):
    type: Literal["deploy_status"] = "deploy_status"
    logs: list = []
    target: str | None = None
    is_running: bool = False
