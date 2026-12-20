from enum import Enum
from typing import Optional

from pydantic import BaseModel, model_validator


class ContextRefType(str, Enum):
    TERMINAL = "terminal"
    BROWSER = "browser"
    SERVICE = "service"
    TASK = "task"


class ContextRef(BaseModel):
    """A live object the user attached to a prompt; the agent reaches it through the `mrgr` CLI.

    - terminal / browser: `id` is the session id.
    - service: `id` is the deployment service name and `env` its environment name
      (a service name is only unique within its environment).
    - task: `id` is the task id, `label` its title.

    `label` is what the user sees in the UI."""

    type: ContextRefType
    id: str
    env: Optional[str] = None
    label: Optional[str] = None

    @model_validator(mode="after")
    def _service_needs_env(self) -> "ContextRef":
        if self.type == ContextRefType.SERVICE and not self.env:
            raise ValueError("a service context ref needs `env` (the deployment environment name)")
        return self
