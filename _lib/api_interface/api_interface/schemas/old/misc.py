from typing import Literal

from pydantic import BaseModel


class InitEventSchema(BaseModel):
    type: Literal["init"] = "init"


class PongSchema(BaseModel):
    type: Literal["pong"] = "pong"


class MediaMTXConfigSchema(BaseModel):
    rtsp_url: str
    whep_url: str | None
    api_url: str | None = None
