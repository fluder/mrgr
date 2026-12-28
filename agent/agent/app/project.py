import asyncio
import json
import os
import uuid
from typing import TYPE_CHECKING, Optional
from pydantic import Field, PrivateAttr

from common import Observable
from agent.infra.engines.kv import get_file_kv_storage_engine
from agent.infra.engines.sandbox import get_local_sandbox_engine, get_local_storage_sandbox_engine
from agent.shared.interfaces.project_container import IProjectContainer
from agent.shared.types import Attachment, PromptEvent, PromptEventType
from . import attachments as attachments_store
from .agent import history_store
from .agent.agent_session import HISTORY_SHOWN, AgentSession, TabSettings, Prompt, WaitingMessage
from .deployment.deployment_context import DeploymentContext
from .sandbox import Sandbox
from .sandbox_container import SandboxContainer
from .vault import Vault
from .repository.managed.managed_repository import ManagedRepository
from .repository.managed.managed_repository_session import ManagedRepositorySession
from .repository.physical.physical_repository import PhysicalRepository
from .team.project_messages import path_parts
from .team.project_team import ProjectTeam
from agent.infra.engines.repository.detect import detect_repo_engine
from agent.infra.engines.repository.jj.engine import JJManagedRepositoryEngine
from agent.infra.engines.repository.jj.exchange import display_address
from agent.infra.logging import status_log

from agent.log import error_origin, log_error_type, rpc as logger
from agent.shared.exposure import ui_exposed

if TYPE_CHECKING:
    from .session import Session



class Project(Observable):
    path: Optional[str] = None
    managed_repo_url: Optional[str] = None
    agent_sessions: list[AgentSession] = Field(default_factory=list)
    deployment: DeploymentContext
    vaults: dict[str, Vault] = Field(default_factory=dict)
    # Team PoC: the team working on this project (None until restored).
    team: Optional[ProjectTeam] = None

    _storage: Sandbox = PrivateAttr()
    _vault_storage: Sandbox = PrivateAttr()
    # gc_worktrees() needs every agent session known: not before restore_sessions() ran.
    _sessions_restored: bool = PrivateAttr(default=False)
    _gc_task: Optional[asyncio.Task] = PrivateAttr(default=None)

    def __init__(self, path: str = None, managed_repo_url: str = None):
        location = path or managed_repo_url
        super().__init__(
            path=path,
            managed_repo_url=managed_repo_url,
            deployment=DeploymentContext(
                path=path,
                location=location,
                get_vault=lambda vid: self.vaults.get(vid) if vid else None,
                notify_deploy_finish=self._on_deploy_finish,
                session_label=self._session_label,
                session_member=self._session_member,
                browser_limit=self._browser_limit,
            ),
        )
        self._storage = Sandbox(engine=get_local_storage_sandbox_engine(location, "agent_sessions"), kind="storage")
        self._vault_storage = Sandbox(engine=get_local_storage_sandbox_engine(location, "vault_configs"), kind="storage")
        status_log.track(self, "project")

    @property
    def location(self):
        return self.path or self.managed_repo_url

    async def session_worktree(self, session_id: str, container: IProjectContainer):
        """The worktree the agent session works in, in container (the team decides it for a
        member). Raises when it has none: not a managed repository, or a team talker."""
        session = next((s for s in self.agent_sessions if s.id == session_id), None)
        if session is None:
            raise ValueError(f"agent session {session_id!r} is not open in this project")
        worktree = await session._worktree_in(container)
        if worktree is None:
            raise ValueError("this session works in no worktree" if isinstance(container, ManagedRepositorySession)
                             else "this project has no session worktrees (not a managed repository)")
        return worktree

    def has_agent_session(self, session_id: str) -> bool:
        """Whether an agent session with this id is currently open in the project."""
        return any(s.id == session_id for s in self.agent_sessions)

    def get_agent_session(self, session_id: str) -> Optional[AgentSession]:
        """The open agent session with this id (None: there is none)."""
        return next((s for s in self.agent_sessions if s.id == session_id), None)

    @ui_exposed
    async def get_container(self, ssh_key: Optional[str] = None) -> IProjectContainer:
        if self.managed_repo_url:
            session = await ManagedRepository.open(self.managed_repo_url, JJManagedRepositoryEngine(), ssh_key=ssh_key)
            session._on_branch_changed = lambda branch, path: self.deployment.set_project(path, branch)
            if session.workspace:
                self.deployment.set_project(session.workspace._desc.path, session.workspace.name)
            return session
        else:
            repo_engine = detect_repo_engine(self.path)
            if not repo_engine:
                return SandboxContainer(engine=get_local_sandbox_engine(self.path))
            else:
                return await PhysicalRepository.open(self.path, repo_engine)

    def last_backend(self) -> Optional[str]:
        """The agent of the project's newest agent session (not a team member's) that has one."""
        return next((s.tab_settings.backend for s in reversed(self.agent_sessions)
                     if s.member_id is None and s.tab_settings.backend), None)

    @ui_exposed
    async def create_agent_session(self, backend: Optional[str] = None, id: str = None, session: "Session" = None) -> AgentSession:
        session_id = id or str(uuid.uuid4())
        cwd = _container_cwd(session)
        workspace = None
        container = session.container if session else None
        if isinstance(container, ManagedRepositorySession) and container.workspace is not None:
            # Managed repo: every agent session works in its own isolated workspace of
            # the branch that is open right now, and is listed only under that branch.
            worktree = await container.workspace.get_or_create_worktree(session_id)
            cwd = worktree.path
            workspace = container.workspace.name
        agent_session = AgentSession(
            id=session_id,
            cwd=cwd,
            workspace=workspace,
            tab_settings=TabSettings(backend=backend),
            storage_session=self._storage.create_session(session_id),
            project=self.location,
        )
        await agent_session._persist()
        self.agent_sessions.append(agent_session)
        agent_session.start_in_background()
        return agent_session

    @ui_exposed
    async def destroy_agent_session(self, session_id: str, session: "Session" = None):
        for agent_session in self.agent_sessions:
            if agent_session.id == session_id:
                self.agent_sessions = [s for s in self.agent_sessions if s.id != session_id]
                for android_id, android in list(self.deployment.android_sessions.items()):
                    if android.agent_session_id == session_id:  # its emulator ends with it
                        try:
                            await self.deployment.destroy_android_session(android_id)
                        except Exception:
                            logger.warning("Failed to stop the emulator of agent session %s", session_id, exc_info=True)
                container = session.container if session else None
                if isinstance(container, ManagedRepositorySession) and agent_session.workspace:
                    await agent_session._end_work()  # its prompt is gone with it
                    try:
                        await container.repo.remove_worktree(session_id)
                    except Exception:
                        logger.warning("Failed to remove worktree of agent session %s", session_id, exc_info=True)
                    self._schedule_gc()
                    if agent_session.cwd:
                        try:
                            await self.deployment._discard_worktree(agent_session.cwd)
                        except Exception:
                            logger.warning("Failed to remove deploy copy of agent session %s", session_id, exc_info=True)
                try:
                    await agent_session.delete_files()
                except Exception:
                    logger.warning("Failed to delete agent session file %s", session_id, exc_info=True)
                await self._storage.destroy_session(session_id)
                return

    # -- attachments: upload in pieces, then send the ids ----------

    @ui_exposed
    async def begin_attachment(self, name: str, mime: str, size: int) -> str:
        """Start an upload; returns the attachment id (refused over the size limit)."""
        store = attachments_store.store_for(self.location)
        return (await asyncio.to_thread(store.begin, name, mime, size)).id

    @ui_exposed
    async def append_attachment(self, attachment_id: str, data: str) -> int:
        """The next piece (base64, <= 4 MB raw) of an upload; returns the bytes received."""
        store = attachments_store.store_for(self.location)
        return await asyncio.to_thread(store.append, attachment_id, data)

    @ui_exposed
    async def finish_attachment(self, attachment_id: str) -> Attachment:
        store = attachments_store.store_for(self.location)
        return await asyncio.to_thread(store.finish, attachment_id)

    @ui_exposed
    async def read_attachment(self, attachment_id: str, offset: int = 0, length: int = attachments_store.READ_PIECE) -> dict:
        """A piece of a stored file: {data (base64), offset, size, mime, name}."""
        store = attachments_store.store_for(self.location)
        return await asyncio.to_thread(store.read, attachment_id, offset, length)

    @ui_exposed
    async def attachment_thumbnail(self, attachment_id: str, max_px: int = attachments_store.THUMB_MAX_PX) -> dict:
        """A small copy of an image: {data (base64), mime}."""
        store = attachments_store.store_for(self.location)
        return await asyncio.to_thread(store.thumbnail, attachment_id, max_px)

    @ui_exposed
    async def add_vault(self, name: str, engine: str) -> Vault | None:
        vault_id = str(uuid.uuid4())
        storage_session = self._vault_storage.create_session(vault_id)
        vault = Vault.create(self.location, vault_id, name, engine, storage_session=storage_session,
                             agent_vaults=self.deployment._agent_vaults)
        if vault is None:
            await self._vault_storage.destroy_session(vault_id)
            return None
        self.vaults = {**self.vaults, vault_id: vault}
        await vault._persist()
        return vault

    @ui_exposed
    async def remove_vault(self, vault_id: str) -> None:
        async with self.deployment._agent_vaults.lock:
            self.deployment._agent_vaults.check_release(vault_id)
            vault = self.vaults.get(vault_id)
            self.vaults = {k: v for k, v in self.vaults.items() if k != vault_id}
            if vault is not None:
                async with vault._persist_lock:  # a save that comes later must not bring the vault back
                    storage_session, vault._storage_session = vault._storage_session, None
                    try:
                        if storage_session is not None:
                            await storage_session.remove_file(f"{vault_id}.json")
                    except Exception:
                        logger.warning("Failed to delete vault config %s", vault_id, exc_info=True)
        await self._vault_storage.destroy_session(vault_id)

    @ui_exposed
    async def restore_sessions(self) -> None:
        """Restore the project's agent sessions. Talker/doer sessions come from their meta file
        only (loaded=False): their history is read in the background afterwards, so opening the
        project doesn't wait for it."""
        listing = self._storage.create_session("_list")
        try:
            entries = await listing.list_dir("")
        except Exception:
            await self._storage.destroy_session("_list")
            return
        root = self._storage.cwd
        deferred: list[tuple[AgentSession, dict]] = []
        for entry in sorted(entries, key=lambda e: e.get("modified_at", 0)):
            if entry.get("is_dir") or not entry["path"].endswith(".json"):
                continue
            try:
                data = await _load_meta(root, entry["path"])
                if data is None:
                    continue
                session_id = data["id"]
                ts = data.get("tab_settings") or {}
                tab_settings = TabSettings(
                    model=ts.get("model"),
                    effort=ts.get("effort"),
                    backend=ts.get("backend"),
                    readonly_mode=ts.get("readonly_mode"),
                    draft_prompt=ts.get("draft_prompt"),
                    position=ts.get("position"),
                )
                later = "history" not in data
                history, saved = ([], 0) if later else _parse_history(session_id, data)
                session = AgentSession(
                    id=session_id, name=data.get("name"), cwd=data.get("cwd") or "", workspace=data.get("workspace"),
                    member_id=data.get("member_id"), member_kind=data.get("member_kind"),
                    acp_session_id=data.get("acp_session_id"),
                    tab_settings=tab_settings, history=history, first_prompt=data.get("first_prompt"),
                    done_count=int(data.get("done_count") or 0), saved=saved, loaded=not later,
                    waiting_messages=[WaitingMessage.model_validate(w) for w in (data.get("waiting") or [])],
                    storage_session=self._storage.create_session(session_id),
                    project=self.location,
                )
                if data.get("unused"):
                    session._keep_running = True
                    await session._persist()  # before a waiting message can become a prompt
                self.agent_sessions.append(session)
                if later:
                    deferred.append((session, data))
                # A doer's process starts when its next item does (and resumes its session then).
                if session.cwd and session.tab_settings.backend and session.member_kind != "doer":
                    session.start_in_background()
                session._send_restored_waiting()
            except Exception:
                logger.warning("Failed to restore agent session from %s", entry["path"], exc_info=True)
        await self._storage.destroy_session("_list")
        if deferred:
            self.create_task(self._restore_histories(root, deferred), name="restore-member-histories")
        if not self._sessions_restored and self.managed_repo_url:
            from .repository.managed import managed_repository_workspace as mrw
            mrw.review_listeners.append(self._on_review)
        self._sessions_restored = True
        self._schedule_gc()

    @ui_exposed
    async def restore_team(self) -> None:
        try:
            self.team = await ProjectTeam.restore(self)
        except Exception as e:
            logger.warning("Failed to restore the team of %s: %s", path_parts(self.location or "")[-1], error_origin(e))

    async def restore_vaults(self) -> None:
        listing = self._vault_storage.create_session("_list")
        try:
            entries = await listing.list_dir("")
        except Exception:
            await self._vault_storage.destroy_session("_list")
            return
        for entry in entries:
            if entry.get("is_dir") or not entry["path"].endswith(".json"):
                continue
            try:
                content = await listing.read_file(entry["path"])
                data = json.loads(content)
                vault_id = data.get("id")
                if not vault_id:
                    continue
                name = data.get("name", "")
                engine = data.get("engine", "local_folder")
                storage_session = self._vault_storage.create_session(vault_id)
                vault = Vault.create(self.location, vault_id, name, engine, storage_session=storage_session,
                                     agent_vaults=self.deployment._agent_vaults,
                                     agents_allowed=data.get("agents_allowed") is True)
                if vault is not None:
                    self.vaults = {**self.vaults, vault_id: vault}
                else:
                    await self._vault_storage.destroy_session(vault_id)
            except Exception:
                logger.warning("Failed to restore vault from %s", entry["path"], exc_info=True)
        await self._vault_storage.destroy_session("_list")
        self.deployment._agent_vaults.vaults_loaded = True

    # -- managed repository worktrees ----------

    async def gc_worktrees(self) -> list[str]:
        """Forget the managed repository's worktrees nobody needs any more: of no agent session
        of this project, with nothing waiting for review (ManagedRepository.gc_worktrees()).
        Returns the sessions forgotten (none before the sessions are restored)."""
        if not self.managed_repo_url or not self._sessions_restored:
            return []
        if not os.path.isdir(os.path.join(get_local_storage_sandbox_engine(self.managed_repo_url, "repo").cwd, ".jj")):
            return []  # not cloned yet: opening it here would clone it without the key chosen for it
        container = await self.get_container()
        if not isinstance(container, ManagedRepositorySession):
            return []
        return await container.repo.gc_worktrees(s.id for s in self.agent_sessions)

    def _session_label(self, session_id: str) -> str:
        """A team member's name for its agent session, else a short session id."""
        member = self.team.member_of_session(session_id) if self.team is not None else None
        return (member.name or member.member_id) if member is not None else f"session {session_id[:8]}"

    def _browser_limit(self, member_id: str | None = None) -> int:
        """The team setting "member_browsers" in effect for this member (live, read per browser open)."""
        if self.team is not None:
            return int(self.team._setting("member_browsers", member_id))
        from .team import settings_decl
        return int(settings_decl.setting("member_browsers").default)

    def _session_member(self, session_id: str) -> str | None:
        """The id of the team member whose agent session it is, None when it is of none. Raises when the
        session was closed or the member removed from the team: the agent may still run for a moment."""
        session = self.get_agent_session(session_id)
        if session is None:
            raise PermissionError("this agent session is closed")
        if session.member_id is None:
            return None
        if self.team is None or all(m.member_id != session.member_id for m in self.team.members):
            raise PermissionError("the member this agent works for is no longer in the team")
        return session.member_id

    async def _on_deploy_finish(self, session_id: str, process, ok: bool) -> None:
        # A task of the project: the next deploy of the service cancels the process's own.
        self.create_task(self._send_deploy_finish(session_id, process, ok), name="deploy-finish").add_done_callback(log_error_type)

    async def _send_deploy_finish(self, session_id: str, process, ok: bool) -> None:
        """Send a system message to the team member who started a deploy when it finishes, after
        the project's load if that still runs (it has no team before)."""
        from .project_catalog import catalog
        try:
            await catalog.loaded(self)
        except Exception:  # the load failed (logged there): there is no team to tell
            return
        if self.team is None:
            return
        member = self.team.member_of_session(session_id)
        if member is None:
            return
        if process.name.startswith("Bootstrap: "):
            status = f"Bootstrap finished: {'OK' if ok else 'failed or stopped'}"
        else:
            status = f"Deployment finished: {'OK' if ok else 'FAILED'}"
        text = f"{status}\n{process.name}"
        if not ok:
            tail = "\n".join(process.output_lines[-20:])
            text += f"\n\nLast output:\n{tail}"
        await self.team._send_system_message(member.member_id, text)

    async def _on_detached(self) -> None:
        # Out of the catalog: its session list is stale, its gc must not judge the worktrees any more,
        # and a load still running would add a team nobody stops after this.
        from .project_catalog import catalog
        from .repository.managed import managed_repository_workspace as mrw
        catalog.cancel_load(self)
        if self._on_review in mrw.review_listeners:
            mrw.review_listeners.remove(self._on_review)
        await super()._on_detached()

    async def _on_review(self, url, session_id: str, result) -> None:
        """After a Review action (land, return, drop): what it emptied may be collected."""
        if url == self.managed_repo_url:
            self._schedule_gc()

    def _schedule_gc(self) -> None:
        """gc_worktrees() in the background (one at a time)."""
        if not self.managed_repo_url or (self._gc_task is not None and not self._gc_task.done()):
            return

        async def run() -> None:
            try:
                await self.gc_worktrees()
            except Exception:
                logger.warning("worktree gc of %s failed", display_address(self.location or ""), exc_info=True)
        self._gc_task = self.create_task(run(), name="gc-worktrees")

    async def _restore_histories(self, root: str, sessions: list[tuple[AgentSession, dict]]) -> None:
        """Read the histories of the sessions restore_sessions left without one, newest first."""
        for session, meta in reversed(sessions):
            try:
                data = await _load_history(root, meta)
                history, saved = _parse_history(session.id, data)
                session._keep_running = data["unused"]
                session.restore_history(history, data["done_count"], saved)
            except Exception:
                logger.warning("Failed to restore the history of agent session %s", session.id, exc_info=True)
                session.history_failed()


async def _load_meta(root: str, path: str) -> Optional[dict]:
    """A session's meta file; with its history (_load_history) unless it is a talker's or a
    doer's, whose history restore_sessions reads in the background."""
    meta = await asyncio.to_thread(history_store.load_meta, root, path)
    if meta is None or meta.get("member_kind") in ("talker", "doer"):
        return meta
    return await _load_history(root, meta)


async def _load_history(root: str, meta: dict) -> dict:
    kv = get_file_kv_storage_engine(root, private=True)
    running = await kv.read_all(history_store.running_key(meta["id"]), history_store.RunningLine)
    return await asyncio.to_thread(history_store.load_history, root, meta, running, _enough_history)


def _parse_history(session_id: str, data: dict) -> tuple[list[Prompt], int]:
    """The prompts of a loaded history (running ones closed as done) and how many are in the log."""
    history: list[Prompt] = []
    saved = 0
    for i, prompt_data in enumerate(data["history"]):
        try:
            prompt = Prompt.model_validate(prompt_data)
            prompt.number(prompt_data["seq"])
            if prompt.in_progress:
                prompt.in_progress = False
                prompt.events.append(PromptEvent(type=PromptEventType.DONE))
            history.append(prompt)
            saved += i < data["saved"]
        except Exception:
            data["unused"] = data["unused"] or i >= data["saved"]
            logger.warning("Failed to parse prompt in agent session %s during restore", session_id, exc_info=True)
    return history, saved


def _enough_history(prompts: list[dict]) -> bool:
    """Whether these prompts (from the end of a session's log) fill the UI's timeline window."""
    skip = (PromptEventType.DONE.value, PromptEventType.PROGRESS.value)
    return sum(1 + sum(1 for e in p.get("events") or [] if e.get("type") not in skip) for p in prompts) >= HISTORY_SHOWN


def _container_cwd(session: Optional["Session"]) -> str:
    container = session.container if session else None
    sandbox = container.sandbox if container else None
    return sandbox.cwd if sandbox else ""
