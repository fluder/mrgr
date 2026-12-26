"""Your teams and their members (global, not per project), and the template layers that
belong to them (all teams, one team, one member)."""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import uuid
from typing import Optional

from pydantic import BaseModel, Field

from common import Observable, ObservableRoot
from agent.app.agent import prompts
from . import knowledge_file, settings_decl, storage
from agent.shared.exposure import ui_exposed

logger = logging.getLogger(__name__)

# Every template the team scheduler renders, in the order the UI lists them.
TEAM_TEMPLATES: list[str] = [
    "member_seed.md.j2",
    "seed_persona.md.j2",
    "seed_work.md.j2",
    "seed_tail.md.j2",
    "seed_knowledge.md.j2",
    "reminder.md.j2",
    "delivery.md.j2",
    "inbox_item.md.j2",
    "review_feedback.md.j2",
    "reflection.md.j2",
    "note_request.md.j2",
    "rounds_limit.md.j2",
    "link_notice.md.j2",
    "member_workspace.md.j2",
    "doer_seed.md.j2",
    "doer_item.md.j2",
    "doer_submit_reminder.md.j2",
]

LEVELS = ("all", "team", "member")
_LEVEL_LABEL = {"all": "all teams", "team": "team", "member": "member", "builtin": "built-in"}


class TeamMember(Observable):
    id: str
    name: str = ""
    role: str = ""
    persona: str = ""
    backend: Optional[str] = None  # agent (harness id); None until chosen
    model: Optional[str] = None
    effort: Optional[str] = None
    doer_model: Optional[str] = None   # its doers' model / effort; None = the same as above
    doer_effort: Optional[str] = None


class Team(Observable):
    id: str
    name: str = ""
    members: list[TeamMember] = Field(default_factory=list)
    # Projects (labels) that use this team; kept up to date by the project team dialog.
    used_in: list[str] = Field(default_factory=list)
    # Team settings (settings_decl.py, level "team"): only values that differ from the default.
    settings: dict[str, int | str] = Field(default_factory=dict)
    # Per member (id): its own values of Sessions settings.
    member_overrides: dict[str, dict[str, int | str]] = Field(default_factory=dict)


class TemplateInfo(BaseModel):
    name: str
    overridden: bool          # this level has its own file
    source: str               # where the text in effect at this level comes from


class TemplateDetail(BaseModel):
    name: str
    level: str
    text: str                 # text in effect at this level
    overridden: bool
    replaces_source: str      # the layer whose text an override at this level replaces
    replaces_text: str
    header: str               # the template's leading {# … #} comment: what it is, its variables


def _header(text: str) -> str:
    text = text.lstrip()
    if text.startswith("{#"):
        end = text.find("#}")
        if end > 0:
            return text[2:end].strip()
    return ""


class TeamCatalog(ObservableRoot):
    teams: list[Team] = Field(default_factory=list)

    @classmethod
    async def restore(cls) -> "TeamCatalog":
        data = await asyncio.to_thread(storage.read_json, storage.teams_file(), {})
        teams = []
        for t in data.get("teams") or []:
            try:
                teams.append(Team(
                    id=t["id"], name=t.get("name", ""), used_in=t.get("used_in") or [],
                    settings=_valid_values(t.get("settings")),
                    member_overrides={mid: v for mid, vals in (t.get("member_overrides") or {}).items()
                                      if (v := _valid_values(vals, overrides=True))},
                    members=[TeamMember(**{k: m.get(k) for k in ("id", "name", "role", "persona", "backend", "model", "effort", "doer_model", "doer_effort") if m.get(k) is not None})
                             for m in t.get("members") or []],
                ))
            except Exception:
                logger.warning("team catalog: skipping a broken team entry", exc_info=True)
        return cls(teams=teams)

    # -- settings (settings_decl.py) ------------------------------------------------------

    @ui_exposed
    async def settings_declaration(self) -> list[dict]:
        """Every team setting, for the settings dialogs (rows, validation, "at session start" tag)."""
        return settings_decl.declaration()

    @ui_exposed
    async def set_setting(self, team_id: str, key: str, value=None, member_id: Optional[str] = None) -> None:
        """Set a team setting (member_id: that member's override). value None = back to the default
        (the team's value for an override). Raises SettingError for a value out of range."""
        team = self.team(team_id)
        decl = settings_decl.setting(key)
        if decl.level == "link":
            raise settings_decl.SettingError(key, f"{decl.name} is set per link of two projects (Project team dialog)")
        if decl.level != "team":
            raise settings_decl.SettingError(key, f"{decl.name} is set per project (Project team dialog)")
        if member_id:
            self.member(team_id, member_id)
            if not decl.member_override:
                raise settings_decl.SettingError(key, f"{decl.name} has no member overrides")
            mine = dict(team.member_overrides.get(member_id) or {})
            if value is None:
                mine.pop(key, None)
            else:
                mine[key] = settings_decl.validate(key, value)
            overrides = {k: v for k, v in team.member_overrides.items() if k != member_id}
            team.member_overrides = {**overrides, member_id: mine} if mine else overrides
        else:
            values = dict(team.settings)
            stored = None if value is None else settings_decl.validate(key, value)
            if stored is None or (stored == decl.default and not decl.follows):
                values.pop(key, None)
            else:
                values[key] = stored
            team.settings = values
        await self._persist()

    @ui_exposed
    async def running_sessions(self, team_id: str, keys: Optional[list[str]] = None, models: bool = False,
                               member_ids: Optional[list[str]] = None) -> int:
        """How many running sessions "apply now" would restart for these changes: changed keys that
        are read at session start, or any model change. member_ids: only those members
        (a change of their overrides / models); none = every member of the team."""
        self.team(team_id)
        if not self._needs_restart(keys, models):
            return 0
        from .project_team import teams_using
        return sum(len(pt.running_members(member_ids)) for pt in teams_using(team_id))

    @ui_exposed
    async def apply_changes(self, team_id: str, mode: str = "next", keys: Optional[list[str]] = None,
                            models: bool = False, member_ids: Optional[list[str]] = None) -> int:
        """Values are saved by set_setting / update_member already. mode "next": running sessions
        keep the old values until their next fresh session (0). mode "now": each affected running
        session writes its state note and starts fresh with the seed; returns how many."""
        self.team(team_id)
        if mode not in ("next", "now"):
            raise ValueError(f"unknown apply mode {mode!r}")
        if mode == "next" or not self._needs_restart(keys, models):
            return 0
        from .project_team import teams_using
        count = 0
        for pt in teams_using(team_id):
            for member_id in pt.running_members(member_ids):
                try:
                    await pt.rotate(member_id, reason="settings")
                    count += 1
                except Exception:
                    logger.warning("team catalog: restarting %s for new settings failed", member_id, exc_info=True)
        return count

    @ui_exposed
    def setting_value(self, team_id: str, key: str, member_id: Optional[str] = None):
        """The value in effect: the member's override, else the team's value, else the same of the
        setting it follows, else the default."""
        decl = settings_decl.setting(key)
        try:
            team = self.team(team_id)
        except ValueError:
            return decl.default
        mine = team.member_overrides.get(member_id) or {}
        for k in filter(None, (key, decl.follows)):
            if k in mine or k in team.settings:
                return mine.get(k, team.settings.get(k))
        return decl.default

    # -- built-in knowledge files (knowledge_file.py) ---------------------------------------

    @ui_exposed
    async def kb_files(self) -> list[dict]:
        """The built-in knowledge files a new member can start with: [{"id", "name"}]."""
        return await asyncio.to_thread(knowledge_file.builtin_files)

    @ui_exposed
    async def kb_file(self, file_id: str) -> str:
        """The text of a built-in knowledge file."""
        return await asyncio.to_thread(knowledge_file.builtin_text, file_id)

    # -- lookups -------------------------------------------------------------------------

    @ui_exposed
    def team(self, team_id: str) -> Team:
        for t in self.teams:
            if t.id == team_id:
                return t
        raise ValueError(f"no team {team_id!r}")

    @ui_exposed
    def member(self, team_id: str, member_id: str) -> TeamMember:
        for m in self.team(team_id).members:
            if m.id == member_id:
                return m
        raise ValueError(f"no member {member_id!r} in team {team_id!r}")

    # -- teams ---------------------------------------------------------------------------

    @ui_exposed
    async def create_team(self, name: str) -> Team:
        name = (name or "").strip() or "New team"
        team = Team(id=uuid.uuid4().hex[:12], name=name)
        self.teams = [*self.teams, team]
        await self._persist()
        return team

    @ui_exposed
    async def update_team(self, team_id: str, name: str) -> None:
        team = self.team(team_id)
        team.name = (name or "").strip() or team.name
        await self._persist()

    @ui_exposed
    async def update_member(
        self, team_id: str, member_id: str, name: str, role: str = "", persona: str = "",
        backend: Optional[str] = None, model: Optional[str] = None, effort: Optional[str] = None,
        doer_model: Optional[str] = None, doer_effort: Optional[str] = None,
    ) -> None:
        """doer_model / doer_effort: None = unchanged (callers that don't know them),
        "" = the same as the talker's."""
        member = self.member(team_id, member_id)
        name = (name or "").strip()
        if not name:
            raise ValueError("a member needs a name")
        if any(m.id != member_id and m.name.lower() == name.lower() for m in self.team(team_id).members):
            raise ValueError(f"the team already has a member called {name!r}")
        member.name = name
        member.role = role or ""
        member.persona = persona or ""
        member.backend = backend or None
        member.model = model or None
        member.effort = effort or None
        if doer_model is not None:
            member.doer_model = doer_model or None
        if doer_effort is not None:
            member.doer_effort = doer_effort or None
        await self._persist()

    @ui_exposed
    async def copy_team(self, team_id: str) -> Team:
        src = self.team(team_id)
        team = Team(id=uuid.uuid4().hex[:12], name=_copy_name(src.name, {t.name for t in self.teams}),
                    settings=dict(src.settings))
        idx = self.teams.index(src)
        self.teams = [*self.teams[:idx + 1], team, *self.teams[idx + 1:]]
        await asyncio.to_thread(_copy_dir, storage.team_templates_dir(src.id), storage.team_templates_dir(team.id))
        for m in src.members:
            await self._copy_member_into(src, m, team)
        await self._persist()
        return team

    @ui_exposed
    async def copy_member(self, team_id: str, member_id: str, target_team_id: Optional[str] = None) -> TeamMember:
        member = self.member(team_id, member_id)
        target = self.team(target_team_id or team_id)
        copy = await self._copy_member_into(self.team(team_id), member, target)
        await self._persist()
        return copy

    @ui_exposed
    async def remove_team(self, team_id: str) -> None:
        team = self.team(team_id)
        if team.used_in:
            raise ValueError(f"team {team.name!r} is used in: {', '.join(team.used_in)}. Assign another team there first.")
        self.teams = [t for t in self.teams if t.id != team_id]
        await self._persist()
        await asyncio.to_thread(shutil.rmtree, os.path.dirname(storage.team_templates_dir(team_id)), True)

    @ui_exposed
    async def remove_member(self, team_id: str, member_id: str) -> None:
        team = self.team(team_id)
        self.member(team_id, member_id)
        team.members = [m for m in team.members if m.id != member_id]
        team.member_overrides = {k: v for k, v in team.member_overrides.items() if k != member_id}
        await self._persist()
        await asyncio.to_thread(shutil.rmtree, os.path.dirname(storage.member_templates_dir(team_id, member_id)), True)

    # -- members -------------------------------------------------------------------------

    @ui_exposed
    async def add_member(self, team_id: str, name: str, role: str = "", kb: str = "") -> TeamMember:
        """`kb`: the text of a knowledge file (knowledge_file.py). The member starts with it in every
        project of the team. A file that can't be read is an error, and no member is added."""
        team = self.team(team_id)
        for field, value in (("name", name), ("role", role), ("kb", kb)):
            if not isinstance(value or "", str):
                raise ValueError(f"{field} must be text")
        if kb:
            await asyncio.to_thread(knowledge_file.read, kb)
        member = TeamMember(id=uuid.uuid4().hex[:12], name=(name or "").strip() or "New member", role=(role or "").strip())
        path = storage.member_knowledge_file(team_id, member.id)
        try:
            if kb:
                await asyncio.to_thread(storage.write_text, path, kb)
            team.members = [*team.members, member]
            await self._persist()
        except BaseException:
            team.members = [m for m in team.members if m.id != member.id]
            shutil.rmtree(os.path.dirname(path), ignore_errors=True)
            raise
        return member

    @ui_exposed
    async def move_member(self, team_id: str, member_id: str, delta: int) -> None:
        team = self.team(team_id)
        members = list(team.members)
        idx = next(i for i, m in enumerate(members) if m.id == member_id)
        new = max(0, min(len(members) - 1, idx + int(delta)))
        members.insert(new, members.pop(idx))
        team.members = members
        await self._persist()

    @ui_exposed
    def template_dirs(self, team_id: str, member_id: str) -> list[str]:
        """Override folders for rendering a member's templates, most specific first."""
        return [d for _, d in self._layers("member", team_id, member_id)]

    @ui_exposed
    async def list_templates(self, level: str, team_id: Optional[str] = None, member_id: Optional[str] = None) -> list[TemplateInfo]:
        layers = self._layers(level, team_id, member_id)
        out = []
        for name in TEAM_TEMPLATES:
            src, _ = await asyncio.to_thread(self._effective, layers, name)
            out.append(TemplateInfo(name=name, overridden=src == layers[0][0],
                                    source="here" if src == layers[0][0] else _LEVEL_LABEL[src]))
        return out

    @ui_exposed
    async def get_template(self, level: str, name: str, team_id: Optional[str] = None, member_id: Optional[str] = None) -> TemplateDetail:
        storage.safe_template(name)
        layers = self._layers(level, team_id, member_id)
        src, text = await asyncio.to_thread(self._effective, layers, name)
        rsrc, rtext = await asyncio.to_thread(self._effective, layers[1:], name)
        return TemplateDetail(
            name=name, level=level, text=text, overridden=src == layers[0][0],
            replaces_source=_LEVEL_LABEL[rsrc], replaces_text=rtext,
            header=_header(text) or _header(rtext),
        )

    @ui_exposed
    async def save_template(self, level: str, name: str, text: str, team_id: Optional[str] = None, member_id: Optional[str] = None) -> None:
        storage.safe_template(name)
        prompts.check_syntax(text)  # a template that doesn't parse is never saved
        layers = self._layers(level, team_id, member_id)
        await asyncio.to_thread(storage.write_text, os.path.join(layers[0][1], name), text)

    @ui_exposed
    async def reset_template(self, level: str, name: str, team_id: Optional[str] = None, member_id: Optional[str] = None) -> None:
        storage.safe_template(name)
        layers = self._layers(level, team_id, member_id)
        path = os.path.join(layers[0][1], name)
        try:
            await asyncio.to_thread(os.remove, path)
        except FileNotFoundError:
            pass

    @ui_exposed
    async def overridden_count(self, level: str, team_id: Optional[str] = None, member_id: Optional[str] = None) -> int:
        return sum(1 for t in await self.list_templates(level, team_id, member_id) if t.overridden)

    async def _persist(self) -> None:
        data = {"teams": [{
            "id": t.id, "name": t.name, "used_in": list(t.used_in),
            "settings": dict(t.settings), "member_overrides": {k: dict(v) for k, v in t.member_overrides.items()},
            "members": [{"id": m.id, "name": m.name, "role": m.role, "persona": m.persona,
                         "backend": m.backend, "model": m.model, "effort": m.effort,
                         "doer_model": m.doer_model, "doer_effort": m.doer_effort} for m in t.members],
        } for t in self.teams]}
        await asyncio.to_thread(storage.write_json, storage.teams_file(), data)
        from .project_team import notify_catalog_changed
        notify_catalog_changed()

    @staticmethod
    def _needs_restart(keys: Optional[list[str]], models: bool) -> bool:
        return bool(models) or any(k in settings_decl.BY_KEY and settings_decl.BY_KEY[k].needs_restart
                                   for k in keys or [])

    async def _set_usage(self, team_id: Optional[str], project_label: str, used: bool) -> None:
        changed = False
        for t in self.teams:
            want = used and t.id == team_id
            if want and project_label not in t.used_in:
                t.used_in = [*t.used_in, project_label]
                changed = True
            elif not want and project_label in t.used_in:
                t.used_in = [p for p in t.used_in if p != project_label]
                changed = True
        if changed:
            await self._persist()

    async def _copy_member_into(self, src: Team, member: TeamMember, target: Team) -> TeamMember:
        """A copy of the member in target, with its templates, its setting overrides and the knowledge
        file it was added with.
        Inside the same team: named '<name> copy' and placed right below the original;
        in another team: the same name unless taken, placed at the end."""
        src_team_id = src.id
        names = {m.name for m in target.members}
        name = member.name if member.name.lower() not in {n.lower() for n in names} else _copy_name(member.name, names)
        copy = TeamMember(id=uuid.uuid4().hex[:12], name=name, role=member.role, persona=member.persona,
                          doer_model=member.doer_model, doer_effort=member.doer_effort,
                          backend=member.backend, model=member.model, effort=member.effort)
        if target is src:
            idx = target.members.index(member)
            target.members = [*target.members[:idx + 1], copy, *target.members[idx + 1:]]
        else:
            target.members = [*target.members, copy]
        if src.member_overrides.get(member.id):
            target.member_overrides = {**target.member_overrides, copy.id: dict(src.member_overrides[member.id])}
        await asyncio.to_thread(_copy_dir, storage.member_templates_dir(src_team_id, member.id),
                                storage.member_templates_dir(target.id, copy.id))
        await asyncio.to_thread(_copy_file, storage.member_knowledge_file(src_team_id, member.id),
                                storage.member_knowledge_file(target.id, copy.id))
        return copy

    # -- templates -----------------------------------------------------------------------

    def _layers(self, level: str, team_id: Optional[str], member_id: Optional[str]) -> list[tuple[str, str]]:
        """[(level, dir)] from this level up to all teams, most specific first."""
        if level not in LEVELS:
            raise ValueError(f"unknown template level {level!r}")
        layers: list[tuple[str, str]] = []
        if level == "member":
            self.member(team_id, member_id)
            layers.append(("member", storage.member_templates_dir(team_id, member_id)))
        if level in ("member", "team"):
            self.team(team_id)
            layers.append(("team", storage.team_templates_dir(team_id)))
        layers.append(("all", storage.all_teams_templates_dir()))
        return layers

    @staticmethod
    def _effective(layers: list[tuple[str, str]], name: str) -> tuple[str, str]:
        for lvl, d in layers:
            path = os.path.join(d, name)
            if os.path.isfile(path):
                return lvl, storage.read_text(path)
        return "builtin", prompts.builtin_source(name)


def _valid_values(values, overrides: bool = False) -> dict:
    """Stored setting values that are still declared and valid (others are dropped)."""
    out = {}
    for key, value in (values or {}).items():
        try:
            decl = settings_decl.setting(key)
            if decl.level == "team" and (decl.member_override or not overrides):
                out[key] = settings_decl.validate(key, value)
        except settings_decl.SettingError as exc:
            logger.warning("team catalog: dropping setting %s (%s): %s", key, type(value).__name__, exc)
    return out


def _copy_name(name: str, taken: set[str]) -> str:
    """'<name> copy', or '<name> copy 2', '... copy 3' when taken (case-insensitive)."""
    taken = {t.lower() for t in taken}
    candidate, n = f"{name} copy", 2
    while candidate.lower() in taken:
        candidate, n = f"{name} copy {n}", n + 1
    return candidate


def _copy_file(src: str, dst: str) -> None:
    if os.path.isfile(src):
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copyfile(src, dst)


def _copy_dir(src: str, dst: str) -> None:
    if os.path.isdir(src):
        shutil.copytree(src, dst, dirs_exist_ok=True)


# Restored at startup (agent/agent/cli.py); a placeholder until then.
team_catalog: TeamCatalog = TeamCatalog(teams=[])
