"""Tasks of a project's team: a task is the name of a piece of work with
its owner, assignee and holder; the holder's task worktree has its code. Task events reach the
inboxes of the people involved; delivery puts the task's changes into the user's Review."""
from __future__ import annotations

from common.tracing import traced
import asyncio
import difflib
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field

from agent.shared.types import Attachment
from agent.shared.types.repository import chain_conflict_note

from . import task_store
from .bm25 import Bm25, tokens
from .task_diff import DEFAULT_LINES, lay_out, repo_paths, untouched
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

USER = "user"
_TASK_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_TAG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_TAG_MAX = 24  # characters
_FILE_REF = re.compile(r"\battachment:(\d+)\b")  # `attachment:N` in a text posted with files


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _log_failed_save(save: asyncio.Task) -> None:
    if not save.cancelled() and save.exception():
        logger.error("team: task not saved", exc_info=save.exception())


def _tags(tags: list[str]) -> list[str]:
    """The tags as typed, each once; a bad one is refused."""
    bad = [x for x in tags if len(x) > _TAG_MAX or not _TAG.fullmatch(x)]
    if bad:
        raise ValueError(f"bad tag {bad[0]!r}: a tag has lower case letters, digits and '-' between them, "
                         f"up to {_TAG_MAX} characters")
    return list(dict.fromkeys(tags))


def _age_text(seconds: float) -> str:
    minutes = int(seconds // 60)
    if minutes < 120:
        return f"{minutes} min"
    hours = minutes // 60
    return f"{hours} h" if hours < 48 else f"{hours // 24} days"


# Every task event kind (history entries, plus the comment edits that only notify). Each one but
# the QUIET_EVENTS reaches the people involved and can carry a reminder (task.<event>).
TASK_EVENTS = ("created", "assigned", "started", "comment", "comment_edited", "comment_removed", "transferred",
               "done", "delivered", "withdrawn", "returned", "landed", "dropped", "restored", "rewritten", "merged",
               "closed", "reopened", "paused", "resumed", "owner", "parent", "renamed", "described", "edited", "tagged")
QUIET_EVENTS = ("rewritten", "tagged")


class TaskEntry(BaseModel):
    at: str
    actor: str                    # member id, "user" or "mrgr"
    event: str                    # one of TASK_EVENTS
    text: str = ""
    commits: list[str] = Field(default_factory=list)  # dropped: the commits, so they can be restored
    attachments: list[Attachment] = Field(default_factory=list)  # comment: its files (attachments.py store)
    edited_at: str = ""           # comment: when its author last edited it ("" = never)


class DescriptionVersion(BaseModel):
    """One saved text of a task's description (the shape the task page shows)."""
    n: int
    at: str
    who: str
    text: str
    attachments: list[Attachment] = Field(default_factory=list)


# Cap of one task_history() page.
TASK_HISTORY_LIMIT = 100
TASK_HISTORY_PAGE = 50
# The long texts of a task stub, with what stands in a stub that leaves them out.
TASK_TEXTS = {"description": "", "description_versions": [], "description_comment": None, "note": ""}


class TeamTask(BaseModel):
    id: str
    n: int = 0                    # its place in the list of tasks: only grows, never changes
    title: str = ""
    ref: str = ""
    parent: Optional[str] = None
    owner: str = USER             # member id or "user"
    assignee: Optional[str] = None
    holder: Optional[str] = None  # member whose worktree has the work now
    watchers: list[str] = Field(default_factory=list)
    worktree: Optional[str] = None  # id of the task's line of changes (jj chain) once started
    delivered: bool = False
    closed: bool = False
    created_at: str = ""
    history: list[TaskEntry] = Field(default_factory=list)
    # Task description: what the task is about. Whoever may rename the task may set or replace it
    # while the task is open: an `edited` history entry keeps each new text, earlier texts stay in
    # the history (the versions). The note below is the latest state of the work.
    description: str = ""
    attachments: list[Attachment] = Field(default_factory=list)  # the description's files (attachments.py store)
    # Task note: the important information about the work (state, findings, what is
    # left), written by whoever works on the task; a fresh doer of the task is seeded with it.
    note: str = ""
    note_at: str = ""
    note_by: str = ""             # member id or "user"
    # Paused: the task waits for the user's go (its reason; "" = not paused). While paused no
    # doer work starts on it: queue add/release, start, assign and transfer are refused.
    paused: str = ""
    paused_at: str = ""
    paused_by: str = ""           # member id or "user"
    # Comments by members the user has not seen yet (board badge); 0 once the user opens the task.
    unread_comments: int = 0
    # A story shown without its tasks on the board (view state shared by everyone in the project).
    collapsed: bool = False
    # Free labels (`phone`, `perf`), in the order added; open and closed tasks.
    tags: list[str] = Field(default_factory=list)
    # Computed view fields, sent for a task stub (history omitted) to a page that opted into lazy
    # task history; never stored. See project_task_stub() and ProjectTeam.task_history().
    history_count: int = Field(default=0, exclude=True)
    history_event_count: int = Field(default=0, exclude=True)
    last_activity_at: str = Field(default="", exclude=True)
    description_comment: Optional[TaskEntry] = Field(default=None, exclude=True)
    description_versions: list[DescriptionVersion] = Field(default_factory=list, exclude=True)
    description_edited: bool = Field(default=False, exclude=True)
    # Also computed, only in a stub for a page that opted into lazy task texts: the names of the TASK_TEXTS
    # that are empty here because they were left out, a stamp that changes with any of these texts, and how many
    # versions the description has. The texts come from ProjectTeam.task_texts(). See _leave_out_texts().
    texts_left_out: list[str] = Field(default_factory=list, exclude=True)
    texts_rev: str = Field(default="", exclude=True)
    description_version_count: int = Field(default=0, exclude=True)
    # Time and author of the newest version: the page shows them without loading the versions.
    description_version_at: str = Field(default="", exclude=True)
    description_version_by: str = Field(default="", exclude=True)


# Who gets each event (besides watchers).
def _recipients(task: TeamTask, event: str, extra: Optional[str] = None) -> list[str]:
    who: list[Optional[str]] = []
    if event == "created":
        who = [task.owner]
    elif event == "assigned":
        who = [task.assignee, task.holder if task.holder != task.assignee else None]
    elif event == "started":
        who = [task.owner]
    elif event == "comment":
        who = [task.holder or task.assignee, task.owner]
    elif event == "transferred":
        who = [extra, task.owner]
    elif event in ("done", "delivered", "owner", "parent"):
        who = [task.owner]
    elif event in ("returned", "landed"):
        who = [task.holder, task.owner]
    elif event == "withdrawn":
        who = [USER, task.owner]
    elif event in ("dropped", "restored"):
        who = [task.holder, task.owner]
    elif event == "merged":
        who = [task.owner]
    elif event in ("renamed", "described", "edited"):
        who = [task.owner, task.holder]
    elif event in ("closed", "reopened", "paused", "resumed"):
        who = [task.owner, task.holder, task.assignee]
    out: list[str] = []
    for w in [*who, *task.watchers]:
        if w and w not in out:
            out.append(w)
    return out


def _description_comment_index(task: "TeamTask") -> int:
    """Index in task.history of the comment the page shows as description (when description is empty)."""
    if task.description:
        return -1
    return next((i for i, h in enumerate(task.history) if h.event == "comment"), -1)


def _visible_history(task: "TeamTask") -> list[TaskEntry]:
    """The history entries TaskHistory lists (all but description_comment)."""
    i = _description_comment_index(task)
    return [h for j, h in enumerate(task.history) if j != i]


def _atts_dump(atts) -> list:
    return [a.model_dump(mode="json") if hasattr(a, "model_dump") else a for a in (atts or [])]


def _task_summary(task: "TeamTask") -> dict:
    """Computed stub fields from the task object (shared by snapshot, live op and paging counts)."""
    history = task.history
    desc_i = _description_comment_index(task)
    visible = [h for j, h in enumerate(history) if j != desc_i]
    versions = [{"n": n + 1, "at": h.at, "who": h.actor, "text": h.text,
                 "attachments": _atts_dump(h.attachments)}
                for n, h in enumerate(h for h in history
                                      if h.event in ("described", "edited")
                                      or (h.event == "created" and h.text.strip()))]
    if not versions and task.description:
        versions = [{"n": 1, "at": task.created_at, "who": task.owner, "text": task.description,
                     "attachments": _atts_dump(task.attachments)}]
    return {
        "history_count": len(visible),
        "history_event_count": sum(1 for h in visible if h.event != "comment"),
        "last_activity_at": history[-1].at if history else task.created_at,
        "description_comment": history[desc_i].model_dump(mode="json") if desc_i >= 0 else None,
        "description_versions": versions,
        "description_edited": any(h.event == "edited" for h in history),
    }


def task_stub(task: "TeamTask", data: dict | None = None) -> dict:
    """Dump one task WITHOUT serializing its history, then add the computed stub fields."""
    if data is None:
        data = task.model_dump(mode="json", exclude={"history"})
    else:
        data = dict(data)
    data["history"] = []
    data.update(_task_summary(task))
    return data


def project_task_stub(task: dict) -> dict:
    """Fallback for a task dump dict when no live task object is available."""
    history = task.get("history") or []
    description = task.get("description") or ""
    desc_i = -1
    if not description:
        desc_i = next((i for i, h in enumerate(history) if h.get("event") == "comment"), -1)
    visible = [h for i, h in enumerate(history) if i != desc_i]
    stub = dict(task)
    stub["history"] = []
    stub["history_count"] = len(visible)
    stub["history_event_count"] = sum(1 for h in visible if h.get("event") != "comment")
    stub["last_activity_at"] = (history[-1].get("at", "") if history else task.get("created_at", ""))
    stub["description_comment"] = dict(history[desc_i]) if desc_i >= 0 else None
    versions = [{"n": n + 1, "at": h.get("at", ""), "who": h.get("actor", ""),
                 "text": h.get("text", ""), "attachments": list(h.get("attachments") or [])}
                for n, h in enumerate(h for h in history
                                      if h.get("event") in ("described", "edited")
                                      or (h.get("event") == "created" and (h.get("text") or "").strip()))]
    if not versions and description:
        versions = [{"n": 1, "at": task.get("created_at", ""), "who": task.get("owner", ""),
                     "text": description, "attachments": list(task.get("attachments") or [])}]
    stub["description_versions"] = versions
    stub["description_edited"] = any(h.get("event") == "edited" for h in history)
    return stub


def _texts_rev(stub: dict) -> str:
    """Changes with any of the TASK_TEXTS (their times have only seconds, and a new note leaves no history entry).
    Comparable while the agent runs: after its restart the same texts have another stamp."""
    versions = tuple((v["at"], v["who"], v["text"], str(v["attachments"])) for v in stub["description_versions"])
    return f"{hash((stub['description'], stub['note'], str(stub['description_comment']), versions)) & (2 ** 64 - 1):016x}"


def _leave_out_texts(stub: dict) -> dict:
    """The stub for a page with lazy task texts: a closed task without its long texts, an open one
    without the versions of its description."""
    left_out = list(TASK_TEXTS) if stub["closed"] else ["description_versions"]
    last = stub["description_versions"][-1] if stub["description_versions"] else {"at": "", "who": ""}
    return {**stub, **{name: TASK_TEXTS[name] for name in left_out}, "texts_left_out": left_out,
            "texts_rev": _texts_rev(stub), "description_version_count": len(stub["description_versions"]),
            "description_version_at": last["at"], "description_version_by": last["who"]}


def _team_tasks(session) -> list:
    project = getattr(session, "project", None)
    team = getattr(project, "team", None)
    tasks = getattr(team, "tasks", None)
    return tasks if isinstance(tasks, list) else []


def _task_at(session, index: int):
    tasks = _team_tasks(session)
    return tasks[index] if 0 <= index < len(tasks) else None


def _project_team_dump(team: dict, task_objs: list | None = None, lazy_texts: bool = False) -> dict:
    tasks = team.get("tasks")
    if isinstance(tasks, list):
        team = dict(team)
        if task_objs is not None and len(task_objs) == len(tasks):
            team["tasks"] = [task_stub(task_objs[i], tasks[i]) for i in range(len(tasks))]
        else:
            team["tasks"] = [project_task_stub(t) if isinstance(t, dict) else t for t in tasks]
        if lazy_texts:
            team["tasks"] = [_leave_out_texts(t) if isinstance(t, dict) else t for t in team["tasks"]]
    return team


def project_lazy_project_dump(project: dict, task_objs: list | None = None, lazy_texts: bool = False) -> dict:
    team = project.get("team")
    if isinstance(team, dict):
        project = dict(project)
        project["team"] = _project_team_dump(team, task_objs, lazy_texts)
    return project


def project_lazy_session_dump(session, state: dict) -> dict:
    project = state.get("project")
    if isinstance(project, dict):
        state = dict(state)
        state["project"] = project_lazy_project_dump(project, _team_tasks(session), session.task_texts_lazy)
    return state


def project_lazy_op(session, op: dict) -> dict:
    """Project one change op for an opted-in session (returns a new op when changed)."""
    path = op.get("path") or ""
    value = op.get("value")
    objs = _team_tasks(session)
    lazy_texts = session.task_texts_lazy
    row = _leave_out_texts if lazy_texts else dict
    if path == "/project" and isinstance(value, dict):
        return {**op, "value": project_lazy_project_dump(value, objs, lazy_texts)}
    if path == "/project/team" and isinstance(value, dict):
        return {**op, "value": _project_team_dump(value, objs, lazy_texts)}
    prefix = "/project/team/tasks/"
    if path == "/project/team/tasks" and isinstance(value, list):
        return {**op, "value": _project_team_dump({"tasks": value}, objs, lazy_texts)["tasks"]}
    if path.startswith(prefix):
        rest = path[len(prefix):]
        index, sep, tail = rest.partition("/")
        task = _task_at(session, int(index)) if index.isdigit() else None
        if not sep:
            if op.get("op") in ("add", "replace"):
                if task is not None:
                    return {**op, "value": row(task_stub(task))}
                if isinstance(value, dict):
                    return {**op, "value": row(project_task_stub(value))}
            if isinstance(value, list):
                return {**op, "value": [row(project_task_stub(v)) if isinstance(v, dict) else v for v in value]}
            return op
        # A nested change under one task (not emitted by _put_task today): replace the whole stub.
        if task is not None:
            return {"op": "replace", "path": f"{prefix}{index}", "value": row(task_stub(task))}
    return op


def project_lazy_ops(session, ops: list[dict]) -> list[dict]:
    if not getattr(session, "task_history_lazy", False):
        return ops
    return [project_lazy_op(session, op) for op in ops]


def session_dump_for_ui(session) -> dict:
    """Initial session state: for an opted-in session exclude task history from the dump itself."""
    if not getattr(session, "task_history_lazy", False):
        return session.model_dump(mode="json")
    state = session.model_dump(mode="json",
                               exclude={"project": {"team": {"tasks": {"__all__": {"history"}}}}})
    return project_lazy_session_dump(session, state)


class TaskOps:
    """Mixed into ProjectTeam: task storage, commands and Review integration."""

    # -- commands (members via the CLI facade, the user via ui_* methods) ---------------

    @ui_exposed
    async def task_new(self, actor: str, task_id: str, title: str = "", ref: str = "",
                       parent: Optional[str] = None, description: str = "", note: str = "") -> TeamTask:
        return await self._task_new(actor, task_id, title, ref, parent, description, note=note)

    @ui_exposed
    async def task_start(self, member_id: str, task_id: str, title: str = "", ref: str = "",
                         parent: Optional[str] = None, description: str = "", note: str = "") -> str:
        """`note`: kept in the task's history (a new task's, else the start's)."""
        if not any(t.id == task_id for t in self.tasks):
            await self.task_new(member_id, task_id, title, ref, parent, description, note=note)
            note = ""
        task = self._task(task_id)
        if task.closed:
            raise ValueError(f"task {task_id} is closed (its owner or the user can reopen it: mrgr task reopen {task_id})")
        await self._refuse_while_resolving(self._active_task(member_id), "task start")
        self._refuse_paused(task)
        if task.holder and task.holder != member_id:
            raise ValueError(f"task {task_id} is held by {self._name(task.holder)}: ask them to transfer it to you")
        if task.delivered:
            raise ValueError(f"task {task_id} is delivered and waits for the user's review")
        if task.holder != member_id:
            task = await self._hold(member_id, task, note)
        self._set_active(member_id, task)
        await self._apply_active(member_id)
        return self._worktree_path(task)

    @ui_exposed
    async def task_switch(self, member_id: str, task_id: str) -> str:
        task = self._task(task_id)
        if task.holder != member_id:
            raise ValueError(f"you don't hold task {task_id}" + (f" ({self._name(task.holder)} does)" if task.holder else ""))
        await self._refuse_while_resolving(self._active_task(member_id), "task switch")
        self._set_active(member_id, task)
        await self._apply_active(member_id)
        return self._worktree_path(task)

    @ui_exposed
    async def task_assign(self, actor: str, task_id: str, assignee: str, note: str = "") -> None:
        task = self._task(task_id)
        self._refuse_paused(task)
        target = self._resolve_party(assignee)
        if target == USER:
            raise ValueError("tasks are assigned to members")
        task = task.model_copy(update={"assignee": target})
        self._put_task(task)
        await self._task_event(task, "assigned", actor, note)

    @ui_exposed
    async def task_collapse(self, task_id: str, collapsed: bool) -> None:
        """Show or hide a story's tasks on the board. View state: no history entry, no event."""
        task = self._task(task_id)
        if task.collapsed == collapsed:
            return
        self._put_task(task.model_copy(update={"collapsed": collapsed}))
        await self._save_task(task.id)

    @ui_exposed
    async def task_done(self, member_id: str, task_id: str, note: str = "", hand_back: bool = False) -> str:
        task = self._task(task_id)
        if member_id not in (task.holder, task.assignee):
            raise ValueError(f"only the holder or the assignee of task {task_id} reports it done")
        await self._task_event(task, "done", member_id, note)
        if hand_back and task.owner not in (USER, member_id) and task.holder == member_id:
            await self.task_transfer(member_id, task_id, self._name(task.owner), note="handed back")
            return f"reported done and transferred to {self._name(task.owner)}"
        return "reported done"

    @ui_exposed
    async def task_own(self, actor: str, task_id: str, owner: str) -> None:
        task = self._task(task_id)
        if actor != task.owner and actor != USER:
            raise ValueError("only the owner hands ownership over")
        task = task.model_copy(update={"owner": self._resolve_party(owner)})
        self._put_task(task)
        await self._task_event(task, "owner", actor)

    @ui_exposed
    async def task_parent(self, actor: str, task_id: str, parent: Optional[str]) -> TeamTask:
        """Set (or with parent=None clear) the story a task belongs to. Refuses loops."""
        task = self._task(task_id)
        if actor not in (task.owner, task.holder, USER):
            raise ValueError("only the owner or the holder of a task changes its parent")
        parent = (parent or "").strip() or None
        if parent == task_id:
            raise ValueError("a task can't be its own parent")
        if parent:
            self._task(parent)
            seen: set[str] = set()
            up: Optional[str] = parent
            while up and up not in seen:
                if up == task_id:
                    raise ValueError(f"{parent} is inside {task_id}: that would make a loop")
                seen.add(up)
                up = next((t.parent for t in self.tasks if t.id == up), None)
        if parent == task.parent:
            return task
        old = task.parent
        task = task.model_copy(update={"parent": parent})
        self._put_task(task)
        return await self._task_event(task, "parent", actor, f"{old or 'none'} -> {parent or 'none'}")

    @ui_exposed
    async def task_watch(self, actor: str, task_id: str, watch: bool = True) -> None:
        task = self._task(task_id)
        watchers = [w for w in task.watchers if w != actor] + ([actor] if watch else [])
        self._put_task(task.model_copy(update={"watchers": watchers}))
        await self._save_task(task.id)

    @ui_exposed
    async def task_comment(self, actor: str, task_id: str, text: str) -> None:
        await self._task_comment(actor, task_id, text)

    @ui_exposed
    async def task_edit_comment(self, actor: str, task_id: str, text: str = "", remove: bool = False) -> None:
        """`mrgr task comment <id> --edit <text>` / `--remove`: the author edits (text replaced in place,
        `edited_at` set) or removes (entry dropped) the task's latest comment; a newer comment by
        anyone ends that. The comment's recipients are told; the history gets no new entry."""
        text = (text or "").strip()
        if not remove and not text:
            raise ValueError("empty comment: give the new text, or --remove")
        task = self._task(task_id)
        i = next((i for i in range(len(task.history) - 1, -1, -1) if task.history[i].event == "comment"), None)
        if i is None:
            raise ValueError(f"task {task_id} has no comment")
        entry = task.history[i]
        if entry.actor != actor:
            raise ValueError(f"the latest comment of task {task_id} is {self._party_name(entry.actor)}'s, not yours: "
                             "only your own comment can be edited or removed, and only while no newer comment follows it")
        history, at = list(task.history), _now()
        if remove:
            del history[i]
        else:
            kept = [a for a in entry.attachments if f"attachment:{a.id}" in text]
            history[i] = entry.model_copy(update={"text": text, "attachments": kept, "edited_at": at})
        update: dict = {"history": history}
        if remove and actor != USER and task.unread_comments:
            # the removed comment is the latest one: unread when any member comment is
            update["unread_comments"] = task.unread_comments - 1
        task = task.model_copy(update=update)
        self._put_task(task)
        await self._save_task(task.id)
        event = "comment_removed" if remove else "comment_edited"
        await self._notify_task_event(task, event, actor, self._event_text(task, event, actor, text, None),
                                      at, _recipients(task, "comment"))

    def task_files(self, task: TeamTask, folder: str) -> dict:
        """Read-only copies of the task's files (description, comments) in `folder`'s
        `inbox/<key>/<name>` for `mrgr task show`: {"description": rows, <history index>: rows},
        rows {name, size, path}. Blocking (file copies)."""
        from agent.app import attachments as attachments_store
        out: dict = {}
        if not folder:
            return out
        parts = [("description", task.attachments)] + [(i, h.attachments) for i, h in enumerate(task.history)]
        if not any(a for _, a in parts):
            return out
        store = self._attachments()
        for key, atts in parts:
            for a in atts:
                try:
                    path = store.deliver(a, folder, os.path.dirname(a.path))
                except (OSError, ValueError):
                    logger.warning("team: copying attachment %s of task %s failed", a.id, task.id, exc_info=True)
                    continue
                out.setdefault(key, []).append({"name": a.name, "size": attachments_store.human_size(a.size), "path": path})
        return out

    _HELD_MIN_AGE = 600  # seconds: tasks held longer than this are listed in the idle reminder

    @ui_exposed
    def task_note_read(self, member_id: str, task_id: str) -> dict:
        task = self._note_task(member_id, task_id)
        return {"task": task.id, "note": task.note, "at": task.note_at,
                "by": self._party_name(task.note_by) if task.note_by else ""}

    @ui_exposed
    async def task_note_write(self, actor: str, task_id: str, text: str, doer_session: str = "") -> str:
        """`mrgr task note <task> "<text>"`: replaces the task's note. The member that
        holds the task (talker or doer), its owner or the user write it; the generic task's note is
        its member's own."""
        task = self._note_task(actor, task_id)
        text = (text or "").strip()
        if actor != USER and actor not in (task.holder, task.owner):
            raise ValueError(f"task {task.id} is held by {self._name(task.holder) if task.holder else 'nobody'}: "
                             "only its holder or owner writes its note")
        limit = self._setting("task_note_tokens", actor if actor != USER else task.holder)
        if len(text) // 4 > limit:
            raise ValueError(f"the note is about {len(text) // 4} tokens; the limit is {limit}: keep only what a "
                             "fresh doer needs (state, findings, what is left)")
        now = _now()
        if task.id == "generic":
            self._generic_notes[actor] = {"note": text, "at": now, "by": actor}
            await self._persist()
        else:
            self._put_task(task.model_copy(update={"note": text, "note_at": now, "note_by": actor}))
            await self._save_task(task.id)
        if doer_session:
            self._note_seen(doer_session, now)  # the doer that wrote it needn't get it back
        self._log(actor if actor != USER else (task.holder or ""), "task_note", task=task.id, chars=len(text))
        return f"task note of {task.id} saved ({len(text) // 4} of {limit} tokens)" if text else f"task note of {task.id} cleared"

    @ui_exposed
    async def task_rename(self, actor: str, task_id: str, title: str) -> None:
        title = (title or "").strip()
        if not title:
            raise ValueError("empty title")
        task = self._task(task_id)
        old = task.title
        task = task.model_copy(update={"title": title})
        await self._task_event(task, "renamed", actor, f"{old!r} -> {title!r}")

    @ui_exposed
    async def task_tag(self, actor: str, task_id: str, tags: list[str], remove: bool = False) -> None:
        """`mrgr task tag <task> <tag>...` / `--remove` (and the UI, as "user"): adds or removes tags of an
        open or closed task; whoever may rename a task may. One quiet history entry, none when nothing changes."""
        task = self._task(task_id)
        tags = _tags(tags)
        if not tags:
            raise ValueError("no tags given")
        changed = [x for x in tags if (x in task.tags) == remove]
        if not changed:
            return
        kept = [x for x in task.tags if x not in changed]
        task = task.model_copy(update={"tags": kept if remove else kept + changed})
        self._put_task(task)
        await self._task_event(task, "tagged", actor, f"{'removed' if remove else 'added'} {', '.join(changed)}", quiet=True)

    async def task_set_description(self, actor: str, task_id: str, text: str, files: Optional[list[str]] = None) -> None:
        """`mrgr task description <task> "<text>"` (and the UI): sets or replaces the description of an
        open task; whoever may rename a task may. The first text is a `described` entry (or lives on the
        task when given at creation), each replacement an `edited` entry: every version stays in the history."""
        text = (text or "").strip()
        if not text:
            raise ValueError("empty description")
        task = self._task(task_id)
        if task.closed:
            raise ValueError(f"task {task_id} is closed: its description is not edited")
        text, attached = await self._post_files(actor, text, files, task)
        if not task.description:
            task = task.model_copy(update={"description": text, "attachments": attached})
            await self._task_event(task, "described", actor, text)
            return
        kept = [a for a in task.attachments if f"attachment:{a.id}" in text and a.id not in {b.id for b in attached}]
        history = task.history
        if not any(h.event in ("described", "edited") for h in history):
            # The text given at creation lives only on the task: keep it in the created entry.
            history = [h.model_copy(update={"text": task.description, "attachments": task.attachments})
                       if h.event == "created" and not h.text else h for h in history]
        task = task.model_copy(update={"description": text, "attachments": kept + attached, "history": history})
        await self._task_event(task, "edited", actor, text, attachments=attached)

    @ui_exposed
    async def task_close(self, actor: str, task_id: str, note: str = "") -> None:
        task = self._task(task_id)
        if actor not in (task.owner, task.holder, USER):
            raise ValueError("only the owner or the holder closes a task")
        note = (note or "").strip() or ("closed by user" if actor == USER else "")
        if not note:
            raise ValueError(f"say why: mrgr task close {task_id} --note=\"<reason>\"")
        if task.worktree:
            # A task whose workspace went missing has no work in progress (status() says 0 files):
            # only its handed-in changes are checked then.
            status = await self._worktree_status(task)
            if status is not None and (status.handed_in or status.changes):
                raise ValueError(f"task {task_id} has changes ({status.handed_in} handed in, {status.changes} not handed in): "
                                 f"deliver them, drop them (`mrgr task drop {task_id}` by its doer), or discard them first")
        await self._finish(task, actor, note)

    @ui_exposed
    async def task_reopen(self, actor: str, task_id: str, note: str = "") -> None:
        """A closed task (e.g. a story) is open again; its next `task start` gives it a new worktree."""
        task = self._task(task_id)
        if not task.closed:
            raise ValueError(f"task {task_id} is not closed")
        if actor not in (task.owner, USER):
            raise ValueError(f"only the owner ({self._party_name(task.owner)}) or the user reopens a task")
        # _finish removed the closed task's worktree: drop the stale id so `task start` creates a new one.
        task = task.model_copy(update={"closed": False, "delivered": False, "worktree": None})
        self._put_task(task)
        await self._task_event(task, "reopened", actor, note)

    @ui_exposed
    async def task_transfer(self, member_id: str, task_id: str, to: str, note: str = "") -> str:
        task = self._task(task_id)
        if task.holder != member_id:
            raise ValueError(f"you don't hold task {task_id}")
        self._refuse_paused(task)
        await self._refuse_while_resolving(task, "transfer")
        if task.delivered:
            raise ValueError(f"task {task_id} is delivered and waits for the user's review")
        target = self._member_by_name(to)
        if target.member_id == member_id:
            raise ValueError("that's you")
        if not target.on:
            raise ValueError(f"{target.name} is off in this project")
        if self._doer_working(member_id, task_id):
            raise ValueError(f"your doer is working on task {task_id}: wait for its `mrgr submit` "
                             f"(or take its item out: `mrgr queue remove <item>`), then transfer")
        status = await self._worktree_status(task)
        if status is not None and status.changes:
            raise ValueError(f"hand in your work first (`mrgr worktree commit \"…\"`): {status.changes} file(s) not handed in")
        # The folder stays where it is: the sender's doer process goes first (its jail mounts it).
        await self._release_doer(member_id, task_id)
        task = task.model_copy(update={"holder": target.member_id})
        self._put_task(task)
        if self._active.get(member_id) == task_id:
            self._set_active(member_id, None)
            await self._apply_active(member_id)
        await self._task_event(task, "transferred", member_id, note, extra=target.member_id)
        return f"transferred to {target.name}; your doer no longer works on it, {target.name} continues from what you handed in"

    @ui_exposed
    async def task_deliver(self, member_id: str, task_id: str, note: str = "") -> str:
        task = self._task(task_id)
        if task.holder != member_id:
            raise ValueError(f"you don't hold task {task_id}")
        await self._refuse_while_resolving(task, "deliver")
        status = await self._worktree_status(task)
        if status is None or not status.handed_in:
            raise ValueError("nothing handed in yet: hand in with `mrgr worktree commit \"…\"` first")
        if status.changes:
            raise ValueError(f"hand in the rest first: {status.changes} file(s) not handed in")
        container = await self._get_container()
        # Delivered again: the rework of changes returned to it is done, also when it went into
        # the handed-in changes themselves (resolve, squash, describe) and no hand-in came.
        await (await container.repo.worktree(task.worktree))._clear_returned()
        await container.repo.set_task_visible(task.worktree, True)
        task = task.model_copy(update={"delivered": True})
        self._put_task(task)
        await self._task_event(task, "delivered", member_id, note)
        return f"delivered: {status.handed_in} change(s) wait in the user's Review"

    @ui_exposed
    async def task_changes(self, task: TeamTask) -> list[dict]:
        """The task's handed-in changes still waiting (for `mrgr task show` / `drop`)."""
        if not task.worktree or task.closed:
            return []
        container, ws = await self._task_session_ws(task)
        # The changes and their conflicts are read together (one view).
        conflicted: dict[str, list[str]] = {}
        try:
            conflicted = {c.change_id: c.files for c in await ws.read_chain_conflicts()}
        except Exception:
            logger.debug("team: conflict check of task %s failed", task.id, exc_info=True)
            await ws.refresh()
        changes = list(ws.commits.values())
        return [{"id": c.change_id, "title": (c.description or "").splitlines()[0] if c.description else "",
                 "files": [f.path for f in c.files], "conflicted": conflicted.get(c.change_id, [])} for c in changes]

    async def task_diff(self, task_id: str, change: Optional[str] = None, paths: Optional[list[str]] = None,
                        limit: int = DEFAULT_LINES, stat: bool = False) -> dict:
        """The diff of the task's handed-in changes together, or of one of them (`mrgr task diff`).
        Only reads: no folder is recorded, no conflict check runs."""
        task = self._task(task_id)
        paths = repo_paths(paths or [])
        if limit < 1:
            raise ValueError("--lines: a whole number above 0")
        if change is not None and not change.strip():
            raise ValueError("--change is empty: give the id of a change, or leave it out for all changes")
        repo = (await self._get_container()).repo
        branch = repo.state().session_branch(task.worktree) if task.worktree else None
        commits = []
        if branch:
            desc = await repo.worktree_descriptor(await repo.workspace_descriptor(branch), task.worktree)
            commits = await desc.list_commits()
        # Landing makes new commits of the changes: only their titles are known.
        landed = [h.text.split("\n", 1)[0] for h in task.history if h.event == "landed"]
        if not commits:
            raise ValueError(f"task {task_id} has no handed-in changes to show (work not handed in is not shown)"
                             + (f"; already landed: {'; '.join(landed)}" if landed else ""))
        picked = [c for c in commits if c.change_id.startswith(change)] if change else commits
        if not picked or (change and len(picked) > 1):
            raise ValueError(f"{change!r} is {'more than one change' if picked else 'not a handed-in change'} of task "
                             f"{task_id}; it has: {', '.join(c.change_id[:12] for c in commits)}")
        files = await desc.read_diff(picked[-1].commit_id, compare_with_base=not change, commits=commits,
                                     paths=None if "." in paths else paths)
        if missing := untouched(paths, files):
            raise ValueError(f"the diff does not touch {', '.join(missing)}")
        return {"id": task.id, "changes": [{"id": c.change_id[:12], "title": c.title} for c in picked],
                "one": bool(change), "landed": landed, **await asyncio.to_thread(lay_out, files, limit, stat)}

    @staticmethod
    def _returned(task: TeamTask) -> bool:
        """Whether the user returned changes of the delivered task since its last deliver: its
        holder reworks them (doer work is taken) without a withdraw; the next deliver ends it."""
        last = next((e.event for e in reversed(task.history) if e.event in ("delivered", "withdrawn", "returned")), "")
        return last == "returned"

    @ui_exposed
    async def task_withdraw(self, member_id: str, task_id: str, note: str = "") -> str:
        """Take a delivered task back from the user's Review (the holder only): it is in
        progress again, with all its changes."""
        task = self._task(task_id)
        if task.holder != member_id:
            raise ValueError(f"you don't hold task {task_id}")
        if not task.delivered:
            raise ValueError(f"task {task_id} is not delivered")
        container = await self._get_container()
        await container.repo.set_task_visible(task.worktree, False)
        if container.workspace is not None:
            if cs := await container.workspace.loaded_changeset(task.worktree):
                await cs.forget_review()
        task = task.model_copy(update={"delivered": False})
        self._put_task(task)
        await self._task_event(task, "withdrawn", member_id, note)
        return (f"withdrawn: task {task_id} left the user's Review and is in progress with you again. "
                "Hand in more work, transfer it or deliver it again (`mrgr task drop` deletes changes for good, content included)")

    @ui_exposed
    async def task_drop(self, member_id: str, task_id: str, changes: Optional[list[str]] = None, note: str = "") -> str:
        """Remove handed-in changes of a task for good (the holder only, not while delivered).
        No change ids: all of them."""
        task = self._task(task_id)
        if task.holder != member_id:
            raise ValueError(f"you don't hold task {task_id}")
        if task.delivered:
            raise ValueError(f"task {task_id} is delivered: withdraw it first (`mrgr task withdraw {task_id}`)")
        if not task.worktree:
            raise ValueError(f"task {task_id} has no changes")
        container, ws = await self._task_session_ws(task)
        ids = list(dict.fromkeys(c.strip() for c in (changes or []) if c and c.strip()))
        async with ws._rewriting():
            await ws.refresh()
            delivery = ws.changeset
            before = list(delivery.commits.values())
            if not before:
                raise ValueError(f"task {task_id} has no handed-in changes")
            first, *rest = ids or [c.change_id for c in before]
            titles = await delivery.commit(first)._drop(strict=True, also=rest)
        await ws.refresh()
        after = set(ws.commits)
        if container.workspace is not None:
            container.workspace._schedule_refresh_soon()
        # Commit ids stay in the history: jj keeps abandoned commits, so the user can bring one back.
        gone = [c for c in before if c.change_id not in after]
        text = ", ".join(f"{t} (commit {c.commit_id[:12]})" for t, c in zip(titles, gone)) if len(gone) == len(titles) else ", ".join(titles)
        await self._task_event(task, "dropped", member_id, text + (f" — {note}" if note else ""),
                               commits=[c.commit_id for c in gone])
        return (f"dropped {', '.join(titles)}: deleted for good, their files are NOT in your folder any more; "
                f"{len(after)} handed-in change(s) left in task {task_id}") + await self._conflicts_left(container, ws)

    @ui_exposed
    async def task_describe(self, member_id: str, task_id: str, change: str, text: str) -> str:
        task, container, ws = await self._rewritable(member_id, task_id)
        cid = await self._in_delivery(ws, "describe", change, text)
        await self._after_rewrite(container)
        await self._task_event(task, "rewritten", member_id, f"described {cid}: {text.strip()}", quiet=True)
        return f"change {cid} described" + await self._conflicts_left(container, ws)

    @ui_exposed
    async def task_squash(self, member_id: str, task_id: str, change: str, into: str = "") -> str:
        task, container, ws = await self._rewritable(member_id, task_id)
        src, dst = await self._in_delivery(ws, "squash", change, into)
        await self._after_rewrite(container)
        await self._task_event(task, "rewritten", member_id, f"folded '{src}' into '{dst}'", quiet=True)
        return f"folded '{src}' into '{dst}'" + await self._conflicts_left(container, ws)

    @ui_exposed
    async def task_split(self, member_id: str, task_id: str, change: str, paths: list[str], text: str) -> str:
        task, container, ws = await self._rewritable(member_id, task_id)
        result = await self._in_delivery(ws, "split", change, paths, text)
        await self._after_rewrite(container)
        await self._task_event(task, "rewritten", member_id, f"split {change}: '{text.strip()}' ({', '.join(paths)})", quiet=True)
        return result + await self._conflicts_left(container, ws)

    @ui_exposed
    async def task_move(self, member_id: str, task_id: str, into: str, changes: Optional[list[str]] = None,
                        note: str = "") -> str:
        """Move handed-in changes (all without change ids) of a task to the end of another task's
        changes, each keeping its message. The caller holds both (a task nobody holds yet, e.g.
        just created, it takes); neither is delivered. A task left without changes is closed."""
        into = (into or "").strip()
        if not into:
            raise ValueError("give the target task: --into=<task>")
        if into == task_id:
            raise ValueError("source and target are the same task")
        src, container, src_ws = await self._rewritable(member_id, task_id)
        dst = self._task(into)
        if dst.closed:
            raise ValueError(f"task {into} is closed")
        if dst.delivered:
            raise ValueError(f"task {into} is delivered: withdraw it first (`mrgr task withdraw {into}`)")
        if dst.holder and dst.holder != member_id:
            raise ValueError(f"task {into} is held by {self._name(dst.holder)}: ask them to transfer it to you")
        if not dst.holder:
            dst = await self._hold(member_id, dst)
        _, dst_ws = await self._task_session_ws(dst)
        ids = [c for c in (changes or []) if c and c.strip()]
        async with src_ws._rewriting(dst_ws):
            await src_ws.refresh()
            await dst_ws.refresh()
            delivery = src_ws.changeset
            before = delivery.change_ids
            titles = await delivery.move(ids, dst_ws.changeset)
        await src_ws.refresh()
        left = set(src_ws.commits)
        await self._after_rewrite(container)
        moved_ids = [c for c in before if c not in left]
        moved = moved_ids
        what = ", ".join(f"'{t}' ({c})" for t, c in zip(titles, moved)) + (f" — {note}" if note else "")
        # Who followed the source follows the target now.
        dst = self._task(into)
        watchers = [w for w in [*dst.watchers, src.assignee, *src.watchers] if w and w != dst.holder]
        dst = dst.model_copy(update={"watchers": list(dict.fromkeys(watchers))})
        self._put_task(dst)
        # commits: the moved change ids, so `dropped` here doesn't list them (they live on in <into>).
        await self._task_event(self._task(task_id), "merged", member_id, f"into {into}: {what}", commits=moved_ids)
        await self._task_event(dst, "merged", member_id, f"from {task_id}: {what}")
        out = f"moved {len(moved)} change(s) of task {task_id} into task {into}: {', '.join(repr(t) for t in titles)}"
        if not left:
            status = await self._worktree_status(self._task(task_id))
            if status is not None and status.changes:
                return out + f"; task {task_id} has no handed-in changes left but {status.changes} file(s) not handed in, so it stays open"
            if self._is_story(self._task(task_id)):
                return out + f"; story {task_id} has no changes left and stays open"
            await self._finish(self._task(task_id), member_id, f"merged into {into}")
            return out + f"; task {task_id} had nothing left and is closed"
        return out + f"; {len(left)} change(s) stay in task {task_id}"

    @ui_exposed
    async def task_lost(self, actor: str, task_id: str) -> list[dict]:
        """Dropped changes of the task (they can be restored), newest first."""
        task = self._task(task_id)
        if actor != USER and task.holder != actor:
            raise ValueError(f"you don't hold task {task_id}")
        if not task.worktree:
            return []
        _, ws = await self._task_session_ws(task)
        return [{**x, "dropped": True} for x in ws.state.lost()]

    @ui_exposed
    async def task_restore(self, actor: str, task_id: str, commits: Optional[list[str]] = None) -> str:
        """Bring dropped changes back at the end of the task's changes. No commits: the ones of
        the last drop."""
        task, container, ws = await self._rewritable(actor, task_id)
        wanted = [c.strip() for c in (commits or []) if c and c.strip()]
        if not wanted:
            last = next((h for h in reversed(task.history) if h.event == "dropped" and h.commits), None)
            if last is None:
                raise ValueError("no recorded drop to restore: give the commits (`mrgr task dropped "
                                 f"{task_id}` lists what can be restored)")
            wanted = list(last.commits)
        lost = ws.state.lost()
        ids = []
        for w in wanted:
            match = [x["commit_id"] for x in lost if x["commit_id"].startswith(w) or x["change_id"].startswith(w)]
            if len(match) != 1:
                raise ValueError(f"{w!r}: " + ("not among this task's dropped changes" if not match else "ambiguous"))
            ids.append(match[0])
        # Oldest first, so restored changes keep their original order.
        order = {x["commit_id"]: i for i, x in enumerate(lost)}
        ids.sort(key=lambda c: -order.get(c, 0))
        titles = await ws._restore_commits(ids)
        await self._after_rewrite(container)
        await self._task_event(task, "restored", actor, ", ".join(f"'{t}'" for t in titles), commits=ids)
        return f"restored {', '.join(repr(t) for t in titles)}: they are handed-in changes of task {task_id} again, in its folder"

    @ui_exposed
    def task_history(self, task_id: str, before: Optional[int] = None, limit: int = TASK_HISTORY_PAGE) -> dict:
        """Up to `limit` history entries of task `task_id` below index `before` (default: the end),
        oldest first, as plain dicts: {"items": [...], "more": bool}. The description comment (when
        the task has no description and its first comment is shown as the description) is not in
        the page; it is on the task stub as description_comment."""
        task = self._task(task_id)
        entries = _visible_history(task)
        limit = min(max(int(limit), 1), TASK_HISTORY_LIMIT)
        end = len(entries) if before is None else min(max(int(before), 0), len(entries))
        start = max(0, end - limit)
        return {"items": [e.model_dump(mode="json") for e in entries[start:end]], "more": start > 0}

    @ui_exposed
    def task_texts(self, task_id: str) -> dict:
        """The TASK_TEXTS of task `task_id`, which a page with lazy task texts gets left out of its stub,
        and `texts_rev`: another one on the stub means that these texts are old."""
        stub = task_stub(self._task(task_id))
        return {**{name: stub[name] for name in TASK_TEXTS}, "texts_rev": _texts_rev(stub)}

    @ui_exposed
    def task_info(self, task: TeamTask) -> dict:
        return {
            "id": task.id, "title": task.title, "ref": task.ref, "parent": task.parent,
            "owner": self._party_name(task.owner), "assignee": self._party_name(task.assignee) if task.assignee else "",
            "holder": self._party_name(task.holder) if task.holder else "", "delivered": task.delivered,
            "closed": task.closed, "watchers": [self._party_name(w) for w in task.watchers],
            "folder": self._worktree_path(task) if task.holder else "",
            "description": task.description, "created_at": task.created_at, "tags": task.tags,
            "note": task.note, "note_at": task.note_at, "note_by": self._party_name(task.note_by) if task.note_by else "",
            "paused": task.paused, "paused_at": task.paused_at,
            "paused_by": self._party_name(task.paused_by) if task.paused_by else "",
        }

    @ui_exposed
    async def task_pause(self, actor: str, task_id: str, note: str) -> None:
        """The task waits for the user's go: no doer work starts on it until `task resume`."""
        task = self._task(task_id)
        note = (note or "").strip()
        if actor not in (task.owner, task.holder, USER):
            raise ValueError("only the owner or the holder pauses a task")
        if task.closed:
            raise ValueError(f"task {task_id} is closed")
        if task.paused:
            raise ValueError(f"task {task_id} is already paused: {task.paused}")
        if not note:
            raise ValueError(f"say why: mrgr task pause {task_id} --note=\"<reason>\"")
        task = task.model_copy(update={"paused": note, "paused_at": _now(), "paused_by": actor})
        self._put_task(task)
        await self._task_event(task, "paused", actor, note)

    @ui_exposed
    async def task_resume(self, actor: str, task_id: str, note: str = "") -> None:
        task = self._task(task_id)
        if actor not in (task.owner, task.holder, USER):
            raise ValueError("only the owner or the holder resumes a task")
        if not task.paused:
            raise ValueError(f"task {task_id} is not paused")
        task = task.model_copy(update={"paused": "", "paused_at": "", "paused_by": ""})
        self._put_task(task)
        await self._task_event(task, "resumed", actor, note)
        if task.holder:
            self._kick_doer(task.holder)  # its queued items of the task may go now

    @ui_exposed
    async def ui_set_task_description(self, task_id: str, text: str, attachments: Optional[list[str]] = None) -> None:
        """Sets or (open tasks) replaces the description; `attachments`: images uploaded via
        Project.begin_attachment, referenced in the text as attachment:N (N = 1-based place)."""
        await self.task_set_description(USER, task_id, text, attachments)

    # -- UI (the user) --------------------------------------------------------------------

    @ui_exposed
    async def ui_create_task(self, task_id: str, title: str, assignee: Optional[str] = None,
                             description: str = "") -> None:
        task = await self.task_new(USER, task_id, title, description=description)
        if assignee:
            await self.task_assign(USER, task.id, self._name(assignee))

    @ui_exposed
    async def ui_assign_task(self, task_id: str, member_id: str) -> None:
        await self.task_assign(USER, task_id, self._name(member_id))

    @ui_exposed
    async def ui_comment_task(self, task_id: str, text: str, attachments: Optional[list[str]] = None) -> None:
        """`attachments`: images uploaded via Project.begin_attachment, referenced in the text as
        attachment:N (N = 1-based place)."""
        await self._task_comment(USER, task_id, text, attachments)

    @ui_exposed
    async def ui_mark_task_seen(self, task_id: str) -> None:
        """The user opened the task: its comments are seen (the board badge goes)."""
        task = self._task(task_id)
        if task.unread_comments:
            self._put_task(task.model_copy(update={"unread_comments": 0}))
            await self._save_task(task.id)

    @ui_exposed
    async def ui_close_task(self, task_id: str, note: str = "") -> None:
        await self.task_close(USER, task_id, note)

    @ui_exposed
    async def ui_pause_task(self, task_id: str, note: str) -> None:
        await self.task_pause(USER, task_id, note)

    @ui_exposed
    async def ui_resume_task(self, task_id: str, note: str = "") -> None:
        await self.task_resume(USER, task_id, note)

    @ui_exposed
    async def ui_reopen_task(self, task_id: str, note: str = "") -> None:
        await self.task_reopen(USER, task_id, note)

    @ui_exposed
    async def ui_lost_changes(self, task_id: str) -> list[dict]:
        return await self.task_lost(USER, task_id)

    @ui_exposed
    async def ui_restore_changes(self, task_id: str, commits: list[str]) -> str:
        return await self.task_restore(USER, task_id, commits)

    @ui_exposed
    async def ui_drop_task(self, task_id: str, note: str = "") -> None:
        """The user drops a task with all its work (handed in or not, delivered or not) and closes it."""
        task = self._task(task_id)
        if task.closed:
            raise ValueError(f"task {task_id} is closed")
        if task.worktree:
            container = await self._get_container()
            await container.repo.discard_task_worktree(task.worktree)
            task = task.model_copy(update={"worktree": None})
            self._put_task(task)
        await self._finish(task, USER, "dropped with all its work" + (f": {note}" if note else ""))

    @ui_exposed
    async def ui_reset_generic(self, member_id: str) -> str:
        """The user's reset button of a member's generic task (part D)."""
        return await self.generic_reset(member_id, by=USER)

    @ui_exposed
    async def ui_watch_task(self, task_id: str, watch: bool = True) -> None:
        await self.task_watch(USER, task_id, watch)

    def _description_versions(self, task: TeamTask) -> list[tuple[Optional[int], TaskEntry]]:
        """Every text the description had, oldest first, with its history index (None: the text given
        at creation, never edited, lives only on the task)."""
        out = [(i, h) for i, h in enumerate(task.history)
               if h.event in ("described", "edited") or (h.event == "created" and h.text)]
        if not out and task.description:
            out = [(None, TaskEntry(at=task.created_at, actor=task.owner, event="created",
                                    text=task.description, attachments=task.attachments))]
        return out

    # -- storage -------------------------------------------------------------------------

    async def _load_tasks(self) -> None:
        from agent.infra.engines.kv import get_file_kv_storage_engine
        self._task_kv = get_file_kv_storage_engine(self._root, private=True)
        tasks = []
        keys = await self._task_kv.keys(task_store.PREFIX)
        task_store.check_moved(self._root, keys)
        await self._task_kv.read(keys)
        for i, key in enumerate(keys):
            if i % 20 == 0:
                await asyncio.sleep(0)  # not all in one piece on the event loop
            try:
                task = self._task_kv.peek(key, TeamTask)
                if task_store.task_key(task.id) != key:
                    raise ValueError(f"it holds task {task.id!r}")
            except Exception:
                logger.error("team: %s.json in %s is no readable task: left as it is, not shown", key, self._root,
                             exc_info=True)
                self._unread_tasks.add(key)
                continue
            tasks.append(task)
        self.tasks = sorted(tasks, key=lambda t: t.n)

    async def _save_task(self, task_id: str) -> None:
        """Store one task. A task of its own: the change is in memory already, so it is stored even when
        the caller is cancelled."""
        save = asyncio.create_task(self._write_task(task_id))
        try:
            await asyncio.shield(save)
        except asyncio.CancelledError:
            save.add_done_callback(_log_failed_save)  # nobody waits for its error any more
            raise

    async def _write_task(self, task_id: str) -> None:
        # What is stored is the task as it is once the lock is there: an older state never lands last.
        key = task_store.task_key(task_id)
        async with self._task_kv.lock({key: TeamTask}, sync=True) as tx:
            tx[key] = self._task(task_id)

    def _task(self, task_id: str) -> TeamTask:
        for t in self.tasks:
            if t.id == task_id:
                return t
        raise ValueError(f"no task {task_id!r}")

    def _task_of_worktree(self, wt_id: str) -> Optional[TeamTask]:
        return next((t for t in self.tasks if t.worktree == wt_id), None)

    def _delivered_at(self, url: Optional[str], wt_id: str) -> float:
        """Unix seconds of the last delivery of the worktree's task (0: no task of this team, or none
        in its history)."""
        task = self._task_of_worktree(wt_id) if url == self._project.managed_repo_url else None
        at = next((e.at for e in reversed(task.history) if e.event == "delivered"), "") if task else ""
        try:
            t = datetime.fromisoformat(at)
        except ValueError:
            return 0.0
        return (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).timestamp()

    def _task_similar(self, query: str) -> list[tuple[float, TeamTask]]:
        """All tasks (open and closed) that share words with `query`, most similar first (BM25 over
        id, title and description; about 1.0 = the same words). The index lives in memory and is rebuilt
        on the first search after a task's id, title or description changed."""
        key = tuple((t.id, t.title, t.description) for t in self.tasks)
        if self._task_index is None or self._task_index[0] != key:
            self._task_index = (key, Bm25({t.id: f"{t.id} {t.title} {t.description}" for t in self.tasks}))
        by_id = {t.id: t for t in self.tasks}
        found = self._task_index[1].similarity(query)
        return sorted(((s, by_id[i]) for i, s in found.items()), key=lambda x: -x[0])

    def _close_reason(self, task: TeamTask) -> str:
        """Why a closed task was closed, in one short line: the text of its last close, else the user's
        last comment; "" when there is neither or the task is open."""
        if not task.closed:
            return ""
        text = next((h.text for h in reversed(task.history) if h.event == "closed"), "").strip()
        label = ""
        if not text:
            text = next((h.text for h in reversed(task.history) if h.event == "comment" and h.actor == USER), "").strip()
            label = "comment of the user: "
        line = text.partition("\n")[0].strip()
        return label + (line if len(line) <= 100 else line[:99].rstrip() + "…") if line else ""

    def _task_search(self, query: str) -> list[tuple[float, TeamTask]]:
        """`mrgr task search`: tasks whose tags have every word of `query` first (all of them), then
        those that share words with it, most similar first (15 at most). A tag's parts count as words."""
        words = set((query or "").lower().split())
        score = {t.id: s for s, t in self._task_similar(query)}
        found = [(len(words & {w for x in t.tags for w in (x, *x.split("-"))}), score.get(t.id, 0.0), t)
                 for t in self.tasks]
        found = sorted((f for f in found if f[0] or f[1]), key=lambda f: (f[0] < len(words), -f[1]))
        tagged = sum(f[0] == len(words) for f in found)
        return [(s, t) for _, s, t in found[:max(15, tagged)]]

    def _similar_tags(self, tag: str) -> list[str]:
        """Tags in use that look like `tag` (a common word or close spelling); [] when `tag` itself is in use."""
        used = sorted({x for t in self.tasks for x in t.tags})
        if tag in used:
            return []
        close = difflib.get_close_matches(tag, used, n=5)
        return (close + [x for x in used if x not in close and set(tokens(x)) & set(tokens(tag))])[:5]

    async def _task_event(self, task: TeamTask, event: str, actor: str, text: str = "",
                          extra: Optional[str] = None, commits: Optional[list[str]] = None,
                          quiet: bool = False, attachments: Optional[list[Attachment]] = None) -> TeamTask:
        """Record an event in the task's history and (unless quiet) put it into the inboxes of the
        people involved."""
        at = _now()  # the history entry and its inbox messages carry the same stamp
        update: dict = {"history": [*task.history, TaskEntry(at=at, actor=actor, event=event, text=text,
                                                             commits=list(commits or []),
                                                             attachments=list(attachments or []))]}
        if event == "comment" and actor != USER:
            update["unread_comments"] = task.unread_comments + 1
        task = task.model_copy(update=update)
        self._put_task(task)
        await self._save_task(task.id)
        if quiet:
            return task
        await self._notify_task_event(task, event, actor, self._event_text(task, event, actor, text, extra), at,
                                      _recipients(task, event, extra), attachments)
        return task

    async def _notify_task_event(self, task: TeamTask, event: str, actor: str, summary: str, at: str,
                                 recipients: list[str], attachments: Optional[list[Attachment]] = None) -> None:
        """Put a task event's `summary` into the inboxes of `recipients` (not the actor's)."""
        for party in recipients:
            if party == actor:
                continue
            if party == USER:
                await self._add(actor, USER, summary, kind="task_event", task=task.id, event=event, at=at,
                                about=[] if actor != "mrgr" else [m for m in (task.holder, task.owner) if m and m != USER])
                if actor not in (USER, "mrgr"):
                    try:
                        self._notify_user(self._member(actor), summary)
                    except ValueError:
                        pass
            else:
                try:
                    if not self._member(party).on:
                        continue
                except ValueError:
                    continue
                await self._add(actor, party, summary, kind="task_event", task=task.id, event=event, at=at,
                                files=[a.id for a in attachments or []])
                self._kick(party)

    async def _task_new(self, actor: str, task_id: str, title: str = "", ref: str = "",
                        parent: Optional[str] = None, description: str = "",
                        files: Optional[list[str]] = None, note: str = "",
                        tags: Optional[list[str]] = None) -> TeamTask:
        """`files`: attachment ids of the description (`mrgr task new --file`); `note`: kept in the
        task's history."""
        tags = _tags(tags or [])
        task_id = (task_id or "").strip()
        if not task_id:
            task_id = str(1 + max([int(t.id) for t in self.tasks if t.id.isdigit()] or [0]))
        if not _TASK_ID.match(task_id):
            raise ValueError("task id: letters, digits, '.', '_' or '-', up to 64 characters")
        if task_id == "generic":
            raise ValueError("'generic' is every member's builtin task (small work, no delivery): "
                             "add work to it with `mrgr queue add generic \"…\"`")
        if any(t.id == task_id for t in self.tasks):
            raise ValueError(f"task {task_id!r} already exists")
        key = task_store.task_key(task_id)
        if key in self._unread_tasks:
            raise ValueError(f"task {task_id!r} exists but its file can't be read ({key}.json in the team's folder): "
                             "take another id")
        if parent:
            self._task(parent)
        if files and not (description or "").strip():
            raise ValueError("files go with the description: give --description too")
        description, attached = await self._post_files(actor, (description or "").strip(), files)
        task = TeamTask(id=task_id, n=1 + max((t.n for t in self.tasks), default=0), title=title or "",
                        ref=ref or "", parent=parent or None, owner=actor, created_at=_now(),
                        description=description, attachments=attached, tags=tags)
        self.tasks.append(task)
        return await self._task_event(task, "created", actor, (note or "").strip())

    async def _task_comment(self, actor: str, task_id: str, text: str, files: Optional[list[str]] = None) -> None:
        """`files`: attachment ids of the comment (`mrgr task comment --file`)."""
        text = (text or "").strip()
        if not text:
            raise ValueError("empty comment")
        if (task_id or "").strip() == "generic":
            raise ValueError("comments are disabled on the generic task: "
                             "keep what matters in its note (`mrgr task note generic \"…\"`)")
        task = self._task(task_id)
        text, attached = await self._post_files(actor, text, files, task)
        await self._task_event(task, "comment", actor, text, attachments=attached)

    async def _task_session_ws(self, task: TeamTask):
        container = await self._get_container()
        worktree = await container.repo.worktree(task.worktree)
        return container, worktree

    def _put_task(self, task: TeamTask) -> None:
        """Tasks are values: replace the changed one in the list, so only it is sent to the UI."""
        for i, t in enumerate(self.tasks):
            if t.id == task.id:
                self.tasks[i] = task
                return

    def _party_name(self, party: Optional[str]) -> str:
        if not party:
            return "nobody"
        return party if party in (USER, "mrgr") else self._name(party)

    def _resolve_party(self, name: str) -> str:
        if (name or "").strip().lower() == USER:
            return USER
        return self._member_by_name(name).member_id

    def _event_text(self, task: TeamTask, event: str, actor: str, text: str, extra: Optional[str]) -> str:
        who = self._party_name(actor)
        head = {
            "created": f"{who} created task {task.id}",
            "assigned": f"{who} assigned task {task.id} to {self._party_name(task.assignee)}",
            "started": f"{who} started task {task.id}",
            "comment": f"{who} commented on task {task.id}",
            "comment_edited": f"{who} edited their comment on task {task.id}",
            "comment_removed": f"{who} removed their comment on task {task.id}",
            "transferred": f"{who} transferred task {task.id} to {self._party_name(extra)}",
            "done": f"{who} reports task {task.id} done",
            "delivered": f"{who} delivered task {task.id} to the user's Review",
            "returned": f"the user returned changes of task {task.id}",
            "landed": f"the user landed changes of task {task.id}",
            "withdrawn": f"{who} withdrew task {task.id} from the user's Review",
            "dropped": f"{'the user' if actor == 'mrgr' else who} dropped changes of task {task.id}",
            "restored": f"{who} restored dropped changes of task {task.id}",
            "rewritten": f"{who} reorganised the changes of task {task.id}",
            "merged": f"{who} moved changes of task {task.id}",
            "closed": f"{who} closed task {task.id}",
            "reopened": f"{who} reopened task {task.id}",
            "paused": f"{who} paused task {task.id}",
            "resumed": f"{who} resumed task {task.id}",
            "owner": f"{who} handed ownership of task {task.id} to {self._party_name(task.owner)}",
            "parent": f"{who} changed the parent of task {task.id}",
            "renamed": f"{who} renamed task {task.id}",
            "described": f"{who} set the description of task {task.id}",
            "edited": f"{who} edited the description of task {task.id}",
        }.get(event, f"{who}: {event} on task {task.id}")
        title = f" ({task.title})" if task.title else ""
        return f"{head}{title}" + (f": {text}" if text else "")

    # -- worktrees -----------------------------------------------------------------------

    async def _worktree_status(self, task: TeamTask):
        if not task.worktree:
            return None
        container = await self._get_container()
        worktree = await container.repo.worktree(task.worktree)
        return await worktree.refresh()

    def _worktree_path(self, task: TeamTask) -> str:
        """The task's folder (fixed, whoever holds it); "" before its first start or before the
        repository is open."""
        container = self._container
        return container.repo.task_folder(task.worktree) if task.worktree and container is not None else ""

    async def _held_tasks(self, member_id: str, now: Optional[datetime] = None) -> list[dict]:
        """Open tasks the member has held for over _HELD_MIN_AGE: id, title, how long, and the
        number of handed-in changes when they wait undelivered (ready to deliver?)."""
        now = now or datetime.now(timezone.utc)
        out = []
        for task in self.tasks:
            if task.holder != member_id or task.closed or task.paused:
                continue
            # It got the task at its latest start or transfer (the holder changes only there).
            since = next((e.at for e in reversed(task.history) if e.event in ("started", "transferred")),
                         task.created_at)
            try:
                age = (now - datetime.fromisoformat(since)).total_seconds()
            except (TypeError, ValueError):
                continue
            if age < self._HELD_MIN_AGE:
                continue
            handed_in = 0
            if not task.delivered:
                try:
                    status = await self._worktree_status(task)
                    handed_in = status.handed_in if status is not None else 0
                except Exception:
                    logger.debug("team: status of task %s unavailable", task.id, exc_info=True)
            out.append({"id": task.id, "title": task.title, "age": _age_text(age),
                        "delivered": task.delivered, "handed_in": handed_in})
        return out

    def _set_active(self, member_id: str, task: Optional[TeamTask]) -> None:
        pm = self._member(member_id)
        pm.active_task = task.id if task else None
        self._active[member_id] = task.id if task else None

    async def _apply_active(self, member_id: str) -> None:
        """The talker never has an active task (no `task start` / `switch`, and its jail
        holds no task folder): only doers work in task worktrees (doers.py)."""
        pm = self._member(member_id)
        if not pm.session_id:
            return
        pm.active_task = None
        self._active[member_id] = None
        await self._persist()

    async def _hold(self, member_id: str, task: TeamTask, note: str = "") -> TeamTask:
        """The member takes the task: its worktree is created on first start, in its fixed folder
        (nothing moves when the holder changes)."""
        container = await self._get_container()
        wt_id = task.worktree
        if not wt_id:
            wt_id = f"t{uuid.uuid4().hex[:15]}"
            await container.repo.create_task_worktree(self.branch or container.workspace.name, wt_id)
        task = task.model_copy(update={"holder": member_id, "worktree": wt_id})
        task = await self._task_event(task, "started", member_id, note)
        return task

    async def _post_files(self, actor: str, text: str, files: Optional[list[str]],
                          task: Optional[TeamTask] = None) -> tuple[str, list[Attachment]]:
        """The files of a description or comment (ids uploaded like `msg send --file`, checked the
        same way) stored under a new key; `attachment:N` in the text (N = 1-based place of the
        file) becomes `attachment:<stored id>`. A stored id of `task` already in the text (it may
        be all digits) is kept."""
        files = [f for f in (files or []) if f]
        if not files:
            return text, []
        stored = {a.id for a in task.attachments} | {a.id for h in task.history for a in h.attachments} if task else set()

        def ref(m: re.Match) -> str:
            if m.group(1) in stored:
                return m.group(0)
            n = int(m.group(1))
            if not 1 <= n <= len(files):
                raise ValueError(f"attachment:{n} in the text, but {len(files)} file(s) given")
            return f"attachment:{files[n - 1]}"
        text = _FILE_REF.sub(ref, text)
        if actor == USER:
            return text, await self._ui_files(files)
        return text, await self._item_files(actor, files)

    async def _ui_files(self, files: list[str]) -> list[Attachment]:
        """The user's files of a description or comment: images uploaded in the UI
        (Project.begin_attachment) or already stored, stored under a new key."""
        from agent.app import attachments as attachments_store
        files = list(dict.fromkeys(files))
        attachments_store.check_count(len(files))
        store = self._attachments()
        for f in files:
            att = await asyncio.to_thread(store.get, f)
            if not att.path and await asyncio.to_thread(store.owner, f):
                raise ValueError(f"unknown attachment {f!r}")
            if not att.image:
                raise ValueError(f"{att.name} is not an image: only images go with task descriptions and comments")
        return await asyncio.to_thread(store.attach, files, uuid.uuid4().hex[:12])

    def _note_task(self, member_id: str, task_id: str) -> TeamTask:
        task_id = (task_id or "").strip()
        if task_id == "generic":
            return self._generic_task(member_id)
        return self._task(task_id)

    def _last_comments(self, task: TeamTask, member_id: str) -> tuple[list[dict], int]:
        """The latest comments of the task (seed_comments of the member, oldest first) and how many
        older ones there are."""
        n = self._setting("seed_comments", member_id)
        comments = [h for h in task.history if h.event == "comment"]
        shown = comments[-n:] if n > 0 else []
        return ([{"at": h.at, "who": self._party_name(h.actor), "text": h.text} for h in shown],
                len(comments) - len(shown))

    def _refuse_paused(self, task: TeamTask) -> None:
        if task.paused:
            raise ValueError(f"task {task.id} is paused by {self._party_name(task.paused_by)}: {task.paused} "
                             f"(its owner, its holder or the user resumes it: mrgr task resume {task.id})")

    async def _refuse_while_resolving(self, task: Optional[TeamTask], what: str) -> None:
        """`what` is refused while `mrgr task resolve` has a change open in the task's folder."""
        if task is None or not task.worktree or task.closed:
            return
        container = await self._get_container()
        worktree = await container.repo.worktree(task.worktree)
        opened = (await worktree.refresh()).resolving
        if opened:
            raise ValueError(f"{what} is refused while a resolve is open in task {task.id}'s folder ({opened}): "
                             "finish it first (`mrgr task resolve --done`, or `mrgr task resolve --abort`)")

    def _is_story(self, task: TeamTask) -> bool:
        """A task with child tasks: only the user (or its owner) closes it, never mrgr on its own."""
        return any(t.parent == task.id for t in self.tasks)

    async def _finish(self, task: TeamTask, actor: str, note: str = "") -> None:
        holder = task.holder
        if task.worktree:
            try:
                container = await self._get_container()
                await container.repo.remove_worktree(task.worktree, drop_task=True)
            except Exception:
                logger.warning("team: removing worktree of task %s failed", task.id, exc_info=True)
        task = task.model_copy(update={"closed": True, "delivered": False, "holder": None})
        task = await self._task_event(task, "closed", actor, note, quiet=True)
        told = task.model_copy(update={"holder": holder})  # its last holder hears about it too
        await self._notify_task_event(told, "closed", actor, self._event_text(told, "closed", actor, note, None),
                                      task.history[-1].at, _recipients(told, "closed"))
        for member_id, active in list(self._active.items()):
            if active == task.id:
                self._set_active(member_id, None)
                await self._apply_active(member_id)

    def _active_task(self, member_id: str) -> Optional[TeamTask]:
        tid = self._active.get(member_id)
        return next((t for t in self.tasks if t.id == tid), None) if tid else None

    async def _rewritable(self, actor: str, task_id: str):
        task = self._task(task_id)
        if actor != USER and task.holder != actor:
            raise ValueError(f"you don't hold task {task_id}")
        if task.closed:
            raise ValueError(f"task {task_id} is closed")
        if task.delivered and actor != USER and not self._returned(task):
            raise ValueError(f"task {task_id} is delivered: withdraw it first (`mrgr task withdraw {task_id}`)")
        if not task.worktree:
            raise ValueError(f"task {task_id} has no changes")
        container, ws = await self._task_session_ws(task)
        return task, container, ws

    @staticmethod
    async def _in_delivery(ws, action: str, change: str, *args):
        """One rewrite of a change of the task's delivery (an operation on its session:
        worktree._rewriting())."""
        async with ws._rewriting():
            await ws.refresh()
            return await getattr(ws.changeset.commit(change), action)(*args)

    async def _conflicts_left(self, container, ws) -> str:
        """After a rewrite: the task's handed-in changes still conflicted ("" when none)."""
        try:
            return chain_conflict_note(await ws.read_chain_conflicts())
        except Exception:
            logger.debug("team: conflict check after a rewrite failed", exc_info=True)
            return ""

    async def _after_rewrite(self, container) -> None:
        if container.workspace is not None:
            container.workspace._schedule_refresh_soon()

    # -- Review --------------------------------------------------------------------------

    @traced(kind="background", args=False, attrs=lambda self, url, session_id, result: {"session_id": session_id})
    async def _on_review(self, url: Optional[str], session_id: str, result: Any) -> None:
        if url != self._project.managed_repo_url:
            return
        task = self._task_of_worktree(session_id)
        if task is None:
            return
        outcomes = list(getattr(result, "outcomes", []) or [])
        landed = [o for o in outcomes if o.outcome == "land"]
        returned = [o for o in outcomes if o.outcome == "return"]
        dropped = [o for o in outcomes if o.outcome == "drop"]
        feedback = self._render_for(task.holder, "review_feedback.md.j2", result=result) if task.holder else ""
        if landed:
            text = "; ".join(f"'{o.title.strip(chr(39))}'" for o in landed)
            note = getattr(result, "comment", "") if not returned else ""
            task = await self._task_event(task, "landed", "mrgr", text + (f"\nThe user's note: {note}" if note else ""))
        if dropped:
            text = "\n" + "\n".join(f"- '{o.title.strip(chr(39))}'" + (f": {o.reason}" if o.reason else "") for o in dropped)
            task = await self._task_event(task, "dropped", "mrgr", text,
                                          commits=[o.commit_id for o in dropped if getattr(o, "commit_id", "")])
            if not returned and task.holder and feedback:
                await self._add(USER, task.holder, feedback, kind="review", task=task.id, event="review")
                self._kick(task.holder)
        if returned:
            reasons = "\n".join(f"- '{o.title.strip(chr(39))}': {o.reason}" for o in returned)
            # It stays delivered: the Review keeps its section (locked until the rework is handed
            # in, which then waits there for review as the rest did). The repository keeps it
            # visible, so marking it undelivered here left both out of step: `withdraw` refused
            # ("not delivered") while sync, resolve and transfer treated it as delivered.
            await self._task_event(task, "returned", "mrgr", "\n" + reasons)
            if task.holder and feedback:
                await self._add(USER, task.holder, feedback, kind="review", task=task.id, event="review")
                self._kick(task.holder)
            return
        status = await self._worktree_status(task)
        if status is not None and not status.handed_in and not status.changes and not self._is_story(task):
            await self._finish(task, "mrgr", "all its changes landed" if not dropped else
                               "all its changes landed or were dropped" if landed else "all its changes were dropped")
        elif not landed and status is not None and status.handed_in:
            pass  # changes dropped right away (no submit): the rest of the delivery still waits
        else:
            # The delivery is done but the task goes on: out of the Review (as a withdraw does),
            # so its next hand-ins wait for the next deliver instead of showing up right away.
            try:
                container = await self._get_container()
                await container.repo.set_task_visible(task.worktree, False)
            except Exception:
                logger.warning("team: taking task %s out of the Review failed", task.id, exc_info=True)
            task = task.model_copy(update={"delivered": False})
            self._put_task(task)
            await self._save_task(task.id)
