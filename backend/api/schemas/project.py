from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field

from entity_stream.schemas.stream_event import StreamEventSchema, StreamEventType
from app.entities import Project
from common import IntDatetime

__all__ = ["ProjectSchema", "ProjectStreamEventSchema"]


class ProjectSchema(BaseModel):
    id: str
    account_id: str
    name: str
    description: str = ""
    code: str = ""
    relative_path: str = ""
    repo_url: str = ""  # managed project: the repository it was cloned from (git URL or local path)
    open_tabs: list[str] = Field(default_factory=list)
    active_tab_path: str = ""
    open_tabs_mobile: list[str] = Field(default_factory=list)
    active_tab_path_mobile: str = ""
    open_tabs_review: list[str] = Field(default_factory=list)
    active_tab_path_review: str = ""
    open_tabs_review_mobile: list[str] = Field(default_factory=list)
    active_tab_path_review_mobile: str = ""
    selected_branch: str = ""
    deployment_env: str = ""
    deploy_output_scale: int = 0
    deploy_output_scale_mobile: int = 0
    agent_last_tab: str = ""
    agent_member_tabs: list[str] = Field(default_factory=list)
    agent_tools_folded: bool = False
    agent_tools_folded_mobile: bool = False
    agent_session_order: list[str] = Field(default_factory=list)
    terminal_order: list[str] = Field(default_factory=list)
    last_used_at: int = 0
    created_at: IntDatetime = Field(default_factory=datetime.now)
    updated_at: IntDatetime = Field(default_factory=datetime.now)
    is_deleted: bool = False

    def to_entity(self) -> Project:
        return Project(**self.model_dump())

    @classmethod
    def from_entity(cls, entity: Project) -> "ProjectSchema":
        return cls(**entity.model_dump())


class ProjectStreamEventSchema(StreamEventSchema):
    entity: ProjectSchema

    @classmethod
    def from_debezium_event(cls, event: Any, event_type: StreamEventType):
        return cls(
            stream_ids=[event["account_id"]],
            event_type=StreamEventType.DELETE if event.get("is_deleted") else event_type,
            entity_type="project",
            entity=ProjectSchema(
                id=event["_id"],
                **{k: v for k, v in event.items() if k != "_id"}
            )
        )
