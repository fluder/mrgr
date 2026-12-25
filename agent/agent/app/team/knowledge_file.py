"""The file format of a member's knowledge: entries and reminders as YAML, to export, import
and start a member with (the built-in files in knowledge_templates/).

    format: mrgr-knowledge
    version: 1
    name: Reviewer                     # optional
    knowledge:
      - kind: rule                     # rule | preference | fact (default) | experience
        text: Review the diff first.
        why: Fewer rounds              # optional
        pinned: true                   # optional, default false
        tags: [send.user]              # optional
    reminders:
      events:
        task.assigned: Read the description first.
      timed:
        - every: mon-fri 09:00         # or an interval: 30m, 2h, 1d; times are UTC
          text: Look through the open tasks.
          enabled: false               # optional, default true

`read` gives a fully checked KbFile or raises ValueError with a message for the user, nothing
in between. Limits that depend on the member (reminder length, how many timed ones) are not the
file's: the import checks them."""
from __future__ import annotations

import logging
import os
import re

import yaml
from pydantic import BaseModel, Field

from . import storage
from .knowledge import _kind, _tags
from .reminders import check_event
from .timers import check_every

logger = logging.getLogger(__name__)

FORMAT = "mrgr-knowledge"
VERSION = 1
MAX_BYTES = 1_000_000
MAX_NAME = 100
_MAX_DEPTH = 6
BUILTIN_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "knowledge_templates")


class FileEntry(BaseModel):
    kind: str = "fact"
    text: str
    why: str = ""
    pinned: bool = False
    tags: list[str] = Field(default_factory=list)


class FileTimer(BaseModel):
    every: str                        # as for `mrgr reminder every`: "2h", "mon-fri 09:00"
    text: str
    enabled: bool = True


class KbFile(BaseModel):
    name: str = ""
    knowledge: list[FileEntry] = Field(default_factory=list)
    events: dict[str, str] = Field(default_factory=dict)   # reminder event -> text
    timed: list[FileTimer] = Field(default_factory=list)


def read(text: str) -> KbFile:
    text = text.removeprefix("\ufeff")
    if len(text.encode("utf-8", "replace")) > MAX_BYTES:
        raise ValueError(f"The file is larger than {MAX_BYTES // 1_000_000} MB.")
    data = _parse(text)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError("This is not a knowledge file of mrgr.")
    version = data.get("version")
    if not isinstance(version, str) or not re.fullmatch(r"[1-9][0-9]{0,8}", version):
        raise ValueError(f"The file: version must be a number, now {VERSION}")
    if int(version) > VERSION:
        raise ValueError(f"The file was made by a newer version of mrgr (version {version}). Update mrgr to import it.")
    _fields("The file", data, ("format", "version", "name", "knowledge", "reminders"))
    name = _text("The file", data, "name")
    if len(name) > MAX_NAME or len(name.splitlines()) > 1:
        raise ValueError(f"The file: name must be one line of at most {MAX_NAME} characters")
    reminders = _group("The file", data, "reminders", dict)
    _fields("reminders", reminders, ("events", "timed"))
    events = _group("reminders", reminders, "events", dict)
    out = KbFile(
        name=name,
        knowledge=[_entry(f"Entry {i}", e) for i, e in enumerate(_group("The file", data, "knowledge", list), 1)],
        events=dict(_event(f"Reminder {_short(e)}", e, text) for e, text in events.items()),
        timed=[_timer(f"Timed reminder {i}", t) for i, t in enumerate(_group("reminders", reminders, "timed", list), 1)],
    )
    if not (out.knowledge or out.events or out.timed):
        raise ValueError("The file has no entries.")
    return out


def write(file: KbFile) -> str:
    """The file's text; defaults are left out."""
    data: dict = {"format": FORMAT, "version": VERSION}
    name = " ".join(file.name.split())[:MAX_NAME].strip()
    if name:
        data["name"] = name
    if file.knowledge:
        data["knowledge"] = [{"kind": e.kind, **e.model_dump(exclude_defaults=True)} for e in file.knowledge]
    reminders = {"events": dict(file.events), "timed": [t.model_dump(exclude_defaults=True) for t in file.timed]}
    if any(reminders.values()):
        data["reminders"] = {k: v for k, v in reminders.items() if v}
    return yaml.dump(data, Dumper=_Dumper, allow_unicode=True, sort_keys=False, width=float("inf"))


# -- built-in files ---------------------------------------------------------------------------

def builtin_files() -> list[dict]:
    """[{"id", "name"}] of the files that can be read; a broken one is logged and left out."""
    out = []
    for filename in sorted(os.listdir(BUILTIN_DIR)) if os.path.isdir(BUILTIN_DIR) else []:
        file_id, ext = os.path.splitext(filename)
        if ext != ".yaml":
            continue
        try:
            out.append({"id": file_id, "name": read(builtin_text(file_id)).name or file_id})
        except (OSError, ValueError) as e:
            logger.warning("built-in knowledge file %s left out: %s", filename, e)
    return out


def builtin_text(file_id: str) -> str:
    path = os.path.join(BUILTIN_DIR, f"{storage.safe_id(file_id)}.yaml")
    if not os.path.isfile(path):
        raise ValueError(f"no built-in knowledge file {file_id!r}")
    with open(path, encoding="utf-8") as f:
        return f.read()


# -- YAML -------------------------------------------------------------------------------------

class _Loader(yaml.SafeLoader):
    """The safe loader, stricter: every value stays text (no dates, numbers, yes/no), no aliases
    or type tags, no field twice, limited depth."""
    yaml_implicit_resolvers: dict = {}
    _depth = 0

    def compose_node(self, parent, index):
        event = self.peek_event()
        line = event.start_mark.line + 1
        if isinstance(event, yaml.AliasEvent) or event.anchor:
            raise ValueError(f"Line {line}: references (& and *) are not allowed; put the text in quotes")
        if event.tag:
            raise ValueError(f"Line {line}: type tags (!) are not allowed; put the text in quotes")
        if self._depth >= _MAX_DEPTH:
            raise ValueError(f"Line {line}: nested too deeply")
        self._depth += 1
        node = super().compose_node(parent, index)
        self._depth -= 1
        return node

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key, _ in node.value:
            line = key.start_mark.line + 1
            if not isinstance(key, yaml.ScalarNode):
                raise ValueError(f"Line {line}: a field name must be text")
            if key.value in seen:
                raise ValueError(f"Line {line}: {_short(key.value)} is given twice")
            seen.add(key.value)
        return super().construct_mapping(node, deep)


class _Dumper(yaml.SafeDumper):
    """Texts of several lines as blocks, so that the file is easy to edit."""


def _represent_text(dumper: _Dumper, text: str):
    # The other line breaks of YAML would come back as \n: only double quotes escape them.
    style = '"' if re.search("[\r\x85\u2028\u2029]", text) else "|" if "\n" in text else None
    return dumper.represent_scalar("tag:yaml.org,2002:str", text, style=style)


_Dumper.add_representer(str, _represent_text)


def _parse(text: str):
    try:
        return yaml.load(text, Loader=_Loader)
    except yaml.reader.ReaderError as e:  # a character YAML doesn't allow
        line = text.count("\n", 0, e.position) + 1
    except yaml.MarkedYAMLError as e:
        mark = e.problem_mark or e.context_mark
        line = mark.line + 1 if mark else 1
    raise ValueError(f"This is not a readable YAML file (line {line}).")


# -- checks: `at` is the place in the file, for the message --------------------------------------

def _entry(at: str, data) -> FileEntry:
    _fields(at, data, ("kind", "text", "why", "pinned", "tags"))
    tags = _group(at, data, "tags", list)
    if not all(isinstance(t, str) for t in tags):
        raise ValueError(f"{at}: tags must be a list of names")
    return FileEntry(kind=_at(at, _kind, _text(at, data, "kind")), text=_text(at, data, "text", needed=True),
                     why=_text(at, data, "why"), pinned=_flag(at, data, "pinned", False), tags=_at(at, _tags, tags))


def _event(at: str, event: str, text) -> tuple[str, str]:
    return _at(at, check_event, event), _text(at, {"text": text}, "text", needed=True)


def _timer(at: str, data) -> FileTimer:
    _fields(at, data, ("every", "text", "enabled"))
    every = " ".join(_text(at, data, "every", needed=True).split())
    _at(at, check_every, every)
    return FileTimer(every=every, text=_text(at, data, "text", needed=True), enabled=_flag(at, data, "enabled", True))


def _at(at: str, check, value):
    """check(value), its message with the place in front."""
    if len(value) > MAX_NAME:  # the messages quote the value
        raise ValueError(f"{at}: {_short(str(value))} is too long")
    try:
        return check(value)
    except ValueError as e:
        raise ValueError(f"{at}: {e}") from None


def _fields(at: str, data, known: tuple[str, ...]) -> None:
    if not isinstance(data, dict):
        raise ValueError(f"{at}: fields are needed ({', '.join(known)})")
    for key in data:
        if key not in known:
            raise ValueError(f"{at}: unknown field {_short(key)}; fields: {', '.join(known)}")


def _group(at: str, data: dict, key: str, kind: type):
    """A list or a group of fields; missing or left empty = none."""
    value = data.get(key) or kind()
    if not isinstance(value, kind):
        raise ValueError(f"{at}: {key} must be {'a list' if kind is list else 'a group of fields'}")
    return value


def _text(at: str, data: dict, key: str, needed: bool = False) -> str:
    value = data.get(key, "")
    if not isinstance(value, str):
        raise ValueError(f"{at}: {key} must be text")
    if needed and not value.strip():
        raise ValueError(f"{at}: {key} is missing")
    return value.strip()


def _flag(at: str, data: dict, key: str, default: bool) -> bool:
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, str) or value.lower() not in ("true", "false"):
        raise ValueError(f"{at}: {key} must be true or false")
    return value.lower() == "true"


def _short(value: str) -> str:
    return repr(value if len(value) <= 40 else value[:40] + "…")
