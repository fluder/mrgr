from typing import Any, Literal

from pydantic import BaseModel, Field


class RpcCallStep(BaseModel):
    method: str
    args: list[Any] = Field(default_factory=list)
    kwargs: dict[str, Any] = Field(default_factory=dict)


class RpcCallSchema(BaseModel):
    type: Literal["rpc_call"] = "rpc_call"
    chain: list[RpcCallStep]
