from typing import Optional

from pydantic import BaseModel, Field

from common import Observable


class HarnessEnvVar(BaseModel):
    """An env var a harness reads to authenticate or configure itself."""

    name: str
    # api_key | token | endpoint | selector | path
    kind: str = ""
    secret: bool = True
    # Enough on its own (plus non-secret endpoint vars) for a working session.
    sufficient: bool = False
    description: str = ""


class HarnessAuthMethod(BaseModel):
    """A way the agent says it can be authenticated (ACP `initialize.authMethods`)."""

    id: str
    name: str
    description: Optional[str] = None
    # agent (agent handles it via `authenticate`) | env_var | terminal
    type: str = "agent"
    # Fed credentials/config instead of running a login: "api-key" | "gateway"; None for a real login.
    setup: Optional[str] = None
    # env_var methods: the variables to set.
    vars: list[str] = []


class HarnessInfo(Observable):
    """Catalog entry for a harness that can be installed (an agent backend)."""

    id: str = Field(default="")
    name: str = Field(default="")
    version: str = Field(default="")
    description: str = Field(default="")
    # Routes to many LLM providers; each needs its own credential.
    multi_provider: bool = Field(default=False)
    env_vars: list[HarnessEnvVar] = Field(default_factory=list)
    notes: Optional[str] = Field(default=None)
