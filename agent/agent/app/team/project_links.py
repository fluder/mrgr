"""Links between projects: the contacts of two linked projects may write to each other.

A link belongs to the two projects, not to one of them: one entry per pair, whichever side asks.
The sides are repository URLs (Project.managed_repo_url), never member or team ids: the same team
may work in both projects. No entry = off, with the default limit; off keeps the entry (its limit)."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
from typing import Collection, Optional

from pydantic import BaseModel, Field, PrivateAttr

from common import Observable
from . import catalog as catalog_module, settings_decl, storage
from .catalog import Team, TeamMember

logger = logging.getLogger(__name__)

LIMIT = "link_messages_limit"
_LEAD = "lead"  # the member with this name is the contact unless the user picked one


class ProjectLink(Observable):
    """The teams of both projects hold this same object, so a change shows in both."""
    projects: list[str] = Field(default_factory=list)  # the two repository URLs, sorted
    on: bool = False
    limit: int = int(settings_decl.setting(LIMIT).default)  # messages without the user, both directions together
    count: int = 0                                     # messages since the user last wrote

    _noted: bool = PrivateAttr(default=False)  # the user was told that the limit is reached (saved, not sent to the UI)

    def start_again(self) -> None:
        """The user wrote to one of the contacts."""
        self.count, self._noted = 0, False


class LinkableProject(BaseModel):
    repo_url: str
    team_name: str
    contact: Optional[str] = None  # the contact's name; None: no working member


class ProjectLinks:
    def __init__(self, links: Optional[list[ProjectLink]] = None) -> None:
        self.links = links or []
        self._lock = asyncio.Lock()

    @classmethod
    async def restore(cls) -> "ProjectLinks":
        entries = await asyncio.to_thread(_read_links)
        links = []
        for entry in entries:
            try:
                first, second = sorted(entry["projects"])
                link = ProjectLink(projects=[first, second], on=bool(entry.get("on")),
                                   limit=int(settings_decl.validate(LIMIT, entry["limit"])),
                                   count=int(entry.get("count") or 0))
                link._noted = bool(entry.get("noted"))
                links.append(link)
            except Exception as e:  # its text may hold the address
                logger.warning("project links: skipping a broken entry: %s", type(e).__name__)
        return cls(links)

    def links_of(self, repo_url: Optional[str]) -> list[ProjectLink]:
        """The project's links that are on."""
        return [link for link in self.links if link.on and repo_url in link.projects]

    def others(self, repo_url: Optional[str]) -> list[str]:
        """The projects this one has a link with, on or off."""
        return [url for link in self.links if repo_url in link.projects for url in link.projects if url != repo_url]

    def find(self, repo_url: Optional[str], other: str) -> Optional[ProjectLink]:
        """Their link, if it is on."""
        return next((link for link in self.links_of(repo_url) if other in link.projects), None)

    async def set_on(self, repo_url: str, other: str, on: bool) -> None:
        """Off also starts the count again: nothing is held any more."""
        await self._change(repo_url, other, on=on, **({} if on else {"count": 0, "_noted": False}))

    async def set_limit(self, repo_url: str, other: str, limit: int) -> None:
        await self._change(repo_url, other, limit=int(settings_decl.validate(LIMIT, limit)))

    async def save(self) -> None:
        async with self._lock:
            await self._persist()

    async def _change(self, repo_url: str, other: str, **values) -> None:
        """Set and save fields of the link; what is not saved is taken back."""
        async with self._lock:
            known = self._find(repo_url, other)
            link = known or self._add(repo_url, other)
            old = {field: getattr(link, field) for field in values}
            for field, value in values.items():
                setattr(link, field, value)
            try:
                await self._persist()
            except Exception:
                for field, value in old.items():
                    setattr(link, field, value)
                if known is None:
                    self.links.remove(link)
                raise

    def _find(self, repo_url: str, other: str) -> Optional[ProjectLink]:
        return next((link for link in self.links if set(link.projects) == {repo_url, other}), None)

    def _add(self, repo_url: str, other: str) -> ProjectLink:
        if not repo_url or not other or repo_url == other:
            raise ValueError("a link needs two different projects")
        link = ProjectLink(projects=sorted([repo_url, other]))
        self.links.append(link)
        return link

    async def _persist(self) -> None:
        data = {"links": [{"projects": list(link.projects), "on": link.on, "limit": link.limit,
                           "count": link.count, "noted": link._noted} for link in self.links]}
        await asyncio.to_thread(storage.write_json, _links_file(), data)


def contact_of(team: Optional[Team], off: Collection[str], picked: Optional[str]) -> Optional[TeamMember]:
    """The member of a project that writes to other projects: the one the user picked, else the one
    called Lead, else the first; only working members count. None: there is none."""
    working = [m for m in team.members if m.id not in off] if team else []
    return (next((m for m in working if m.id == picked), None)
            or next((m for m in working if m.name.strip().lower() == _LEAD), None)
            or next(iter(working), None))


async def linkable_project(repo_url: str) -> Optional[LinkableProject]:
    """Team and contact of a project, open or not, read from its files (it is not loaded).
    None: not a cloned project, or it has no team."""
    data = await asyncio.to_thread(_read_project, repo_url) if repo_url else None
    if data is None:
        return None
    team = next((t for t in catalog_module.team_catalog.teams if t.id == data.get("team_id")), None)
    if team is None:
        return None
    contact = contact_of(team, data.get("off") or [], data.get("contact"))
    return LinkableProject(repo_url=repo_url, team_name=team.name, contact=contact.name if contact else None)


def _links_file() -> str:
    return os.path.join(storage.global_root(), "project_links.json")


def _read_links() -> list:
    """The entries of the links file. One of another shape counts as no links; it is kept as a copy,
    the next save replaces it."""
    path = _links_file()
    if not os.path.exists(path):
        return []
    data = storage.read_json(path, None)
    entries = data.get("links") if isinstance(data, dict) else None
    if isinstance(entries, list):
        return entries
    logger.warning("project links: %s is not readable, starting without links (kept as .bad)", path)
    try:
        shutil.copyfile(path, path + ".bad")
    except OSError:
        logger.warning("project links: copying the unreadable file failed", exc_info=True)
    return []


def _read_project(repo_url: str) -> Optional[dict]:
    root = storage.project_root(repo_url)
    if not os.path.isdir(os.path.join(os.path.dirname(root), "repo")):  # its clone (ManagedRepository)
        return None
    data = storage.read_json(os.path.join(root, "project_team.json"), {})
    return data if isinstance(data, dict) else None


# Restored at startup (agent/agent/cli.py); a placeholder until then.
project_links: ProjectLinks = ProjectLinks()
