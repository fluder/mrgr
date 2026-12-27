from datetime import datetime

from pydantic import BaseModel, Field

from app.exceptions import ConflictUpdate

__all__ = ["Project"]


class Project(BaseModel):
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
    selected_branch: str = ""  # last branch selected in the UI, restored on refresh
    deployment_env: str = ""  # last deployment env selected in the UI, restored on refresh
    deploy_output_scale: int = 0  # deploy log output font size (zoom) on desktop; 0 = unset, restored on reopen
    deploy_output_scale_mobile: int = 0  # deploy log output font size (zoom) on mobile; 0 = unset, restored on reopen
    agent_last_tab: str = ""  # agent pane: last tab the user opened (session id or "member:<id>"), restored on reopen
    agent_member_tabs: list[str] = Field(default_factory=list)  # agent pane: open member tabs (member ids)
    agent_tools_folded: bool = False  # agent pane: the row of tool cards is folded, on desktop
    agent_tools_folded_mobile: bool = False  # the same on mobile
    agent_session_order: list[str] = Field(default_factory=list)  # agent pane: order of the session tabs (session ids)
    terminal_order: list[str] = Field(default_factory=list)  # deployment section: order of the terminal tabs (terminal ids)
    last_used_at: int = 0  # Unix ms of the last time the user picked this project; 0 = never
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: datetime = Field(default_factory=datetime.now)
    is_deleted: bool = False

    def get_cwd(self) -> str | None:
        return self.relative_path or None

    def merge(self, other: "Project"):
        if other.updated_at <= self.updated_at:
            raise ConflictUpdate("Conflict update")
        self.name = other.name
        self.description = other.description
        self.code = other.code
        self.relative_path = other.relative_path
        self.repo_url = other.repo_url
        self.open_tabs = other.open_tabs
        self.active_tab_path = other.active_tab_path
        self.open_tabs_mobile = other.open_tabs_mobile
        self.active_tab_path_mobile = other.active_tab_path_mobile
        self.open_tabs_review = other.open_tabs_review
        self.active_tab_path_review = other.active_tab_path_review
        self.open_tabs_review_mobile = other.open_tabs_review_mobile
        self.active_tab_path_review_mobile = other.active_tab_path_review_mobile
        self.selected_branch = other.selected_branch
        self.deployment_env = other.deployment_env
        self.deploy_output_scale = other.deploy_output_scale
        self.deploy_output_scale_mobile = other.deploy_output_scale_mobile
        self.agent_last_tab = other.agent_last_tab
        self.agent_member_tabs = other.agent_member_tabs
        self.agent_tools_folded = other.agent_tools_folded
        self.agent_tools_folded_mobile = other.agent_tools_folded_mobile
        self.agent_session_order = other.agent_session_order
        self.terminal_order = other.terminal_order
        self.last_used_at = other.last_used_at
        self.updated_at = other.updated_at
        self.is_deleted = other.is_deleted
