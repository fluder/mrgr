"""The team settings, declared once.

Every tunable value of a team is one `Setting` below: validation, the rows of the settings
dialogs and `mrgr team settings` are derived from it. A new tunable value = a new entry here,
not a number in the code.

Levels: "team" values live with the team (shared by all its projects; Sessions
settings may be overridden per member), "project" values with the team in one project, "link"
values with a link of two projects (project_links.py; the same in both).
"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel


class SettingError(ValueError):
    """A value a setting doesn't allow; the message is shown at the setting's row."""

    def __init__(self, key: str, message: str) -> None:
        super().__init__(message)
        self.key = key


class Setting(BaseModel):
    key: str
    level: str                     # team | project | link
    group: str                     # team: General | Talker | Doer; project: General | Budget; link: General
    name: str
    desc: str
    kind: str = "num"              # num (whole numbers) | text
    default: int | str
    unit: str = ""
    min: Optional[int] = None
    max: Optional[int] = None
    member_override: bool = False  # a member may have its own value (team Sessions settings)
    needs_restart: bool = False    # read when a session starts: changes reach a fresh session
    follows: str = ""              # while it has no value of its own: this setting's own value, if set


def _team(key: str, group: str, name: str, desc: str, default: int, unit: str = "", min: int = 0,
          max: Optional[int] = None, needs_restart: bool = False, follows: str = "") -> Setting:
    return Setting(key=key, level="team", group=group, name=name, desc=desc, default=default, unit=unit,
                   min=min, max=max, member_override=True, needs_restart=needs_restart, follows=follows)


def _project(key: str, group: str, name: str, desc: str, default: int, unit: str = "", min: int = 0,
             max: Optional[int] = None) -> Setting:
    return Setting(key=key, level="project", group=group, name=name, desc=desc, default=default, unit=unit,
                   min=min, max=max)


SETTINGS: list[Setting] = [
    # -- team, Sessions: General --
    _team("rotate_tokens", "General", "Rotation: context size",
          "A session whose context grows past this starts fresh with a seed.", 120, "k tokens", min=10),
    _team("rotate_percent", "General", "Rotation: % of the context window",
          "…or past this share of the agent's context window, if that is smaller.", 60, "%", min=10, max=95),
    _team("idle_restart_minutes", "General", "Idle restart",
          "A session idle longer than this starts fresh at its next work (0 = never).", 55, "min"),
    _team("interrupt_wait_seconds", "General", "Interrupt wait",
          "How long a running tool call may delay an interrupt.", 600, "s"),
    _team("member_browsers", "General", "Member browsers",
          "How many browsers members may have open at once in one project, all members together. "
          "A number set for one member limits that member; the team number still counts. "
          "Browsers the user opened do not count; lowering it closes nothing. Changes apply at once.",
          5, "browsers", min=1),
    # -- team, Sessions: Talker --
    _team("tail_items", "Talker", "Seed tail size",
          "Recent conversation items in a fresh session's seed.", 20, "items", needs_restart=True),
    _team("tail_text_chars", "Talker", "One message in the seed tail",
          "A longer message in the seed's conversation tail is cut to this.", 1500, "characters", min=100,
          needs_restart=True),
    _team("reminder_tokens", "Talker", "Reminder interval",
          "Context growth between two persona reminders.", 40, "k tokens", min=1),
    _team("kb_seed_chars", "Talker", "KB size in the seed",
          "Knowledge entries in a fresh session's seed; beyond it, titles only.", 60000, "characters",
          needs_restart=True),
    _team("reminder_rules_chars", "Talker", "Rules in the persona reminder",
          "Rules and preferences repeated with a persona reminder. Not set: your own KB size in the seed, if you set one.",
          8000, "characters", follows="kb_seed_chars"),
    _team("reminder_note_chars", "Talker", "Reminder note size",
          "Longest text of one reminder note (event or timed).", 500, "characters", min=50),
    _team("timers_per_member", "Talker", "Timed reminders per member",
          "How many timed reminders a member may have at once.", 20, "reminders"),
    _team("idle_prompt_minutes", "Talker", "Idle prompt delay",
          "How long a member waits idle with an empty inbox before the idle prompt (0 = right away).", 3, "min"),
    _team("note_after", "Talker", "Turns before the state note",
          "Turns of work before the idle prompt asks for a state note.", 5, "turns", min=1),
    _team("note_chars", "Talker", "State note size",
          "Longest state note (`mrgr notes write|set|append`); a write over the limit is refused, "
          "unless it makes the note no longer than it is. Earlier lines go to the log (`mrgr notes log`).", 10000, "characters", min=500),
    _team("notes_seed_lines", "Talker", "Notes log in the seed",
          "Latest log lines a fresh session gets in its seed (0 = none). Older lines: `mrgr notes history`.",
          20, "lines", needs_restart=True),
    _team("notes_seed_chars", "Talker", "Notes log size in the seed",
          "Character cap for the log lines in a fresh session's seed (0 = none).", 3000, "characters",
          min=0, needs_restart=True),
    _team("notes_history_lines", "Talker", "History lines",
          "Latest log lines `mrgr notes history` prints.", 100, "lines", min=0),
    _team("notes_history_chars", "Talker", "History size",
          "Character cap for the lines `mrgr notes history` prints.", 8000, "characters", min=0),
    # -- team, Sessions: Doer --
    _team("task_note_tokens", "Doer", "Task note size",
          "Longest task note (`mrgr task note`); a fresh doer of the task is seeded with it.", 10000, "tokens",
          min=500),
    _team("seed_comments", "Doer", "Task comments in the doer seed",
          "The latest task comments a fresh doer session gets (older ones: `mrgr task show`).", 5, "comments",
          needs_restart=True),
    _team("pinned_kb_tokens", "Doer", "Pinned knowledge budget",
          "Room for pinned KB entries, which go with every doer seed (`mrgr kb pin`).", 2000, "tokens"),
    _team("doer_sessions_listed", "Doer", "Finished doer sessions listed",
          "Finished doer sessions shown in the member's Doer view, besides the open ones.", 5, "sessions"),
    # -- project --
    _project("rounds_limit", "General", "Rounds limit",
             "Messages between two members without a message from the user; more wait for the user.", 6,
             "messages", min=1),
    _project("idle_alert_seconds", "General", "Idle alert",
             "How long a member may sit idle holding others' tasks before their owners hear.", 600, "s"),
    _project("budget_warn_percent", "Budget", "Warning threshold",
             "Share of a daily token limit at which the team is warned.", 80, "%", min=1, max=100),
    # -- link of two projects --
    Setting(key="link_messages_limit", level="link", group="General", name="Messages without you",
            desc="Messages between two linked projects, both directions together, without a message from the user.",
            default=6, unit="messages", min=1),
]

BY_KEY: dict[str, Setting] = {s.key: s for s in SETTINGS}


def setting(key: str) -> Setting:
    try:
        return BY_KEY[key]
    except KeyError:
        raise SettingError(key, f"no setting {key!r}") from None


def validate(key: str, value) -> int | str:
    """The value as stored for the setting, or SettingError."""
    s = setting(key)
    if s.kind == "text":
        return str(value if value is not None else "")
    try:
        if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
            raise ValueError
        number = int(str(value).strip()) if isinstance(value, str) else int(value)
    except (TypeError, ValueError):
        raise SettingError(key, f"{s.name}: a whole number is needed") from None
    if s.min is not None and number < s.min:
        raise SettingError(key, f"{s.name}: at least {s.min}" + (f" {s.unit}" if s.unit else ""))
    if s.max is not None and number > s.max:
        raise SettingError(key, f"{s.name}: at most {s.max}" + (f" {s.unit}" if s.unit else ""))
    return number


def declaration() -> list[dict]:
    """The list served to the UI: one dict per setting, the fields of ``Setting``."""
    return [s.model_dump() for s in SETTINGS]
