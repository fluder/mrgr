"""Named sections of a member's state note (`mrgr notes set|append <section>`).

A section is a `## <name>` heading line and the text under it, up to the next such heading. Text
before the first heading is the unnamed first part (an old note without sections is only that).
Sections keep the order they were created in; the note stays one Markdown file."""
from __future__ import annotations

import re

_HEADING = re.compile(r"^## +(\S.*?)\s*$")


def section_name(name: str) -> str:
    name = " ".join((name or "").split())
    if not name or len(name) > 60:
        raise ValueError("a section name is 1-60 characters, e.g. `in-work`")
    return name


def split(text: str) -> tuple[str, list[list[str]]]:
    """(unnamed first part, [[name, body], …]) in note order."""
    head: list[str] = []
    sections: list[list] = []
    for line in (text or "").splitlines():
        m = _HEADING.match(line)
        if m:
            sections.append([m.group(1), []])
        elif sections:
            sections[-1][1].append(line)
        else:
            head.append(line)
    return "\n".join(head).strip(), [[n, "\n".join(b).strip()] for n, b in sections]


def join(head: str, sections: list[list[str]]) -> str:
    parts = [head] if head else []
    parts += [f"## {n}\n{b}".rstrip() for n, b in sections]
    return "\n\n".join(parts) + ("\n" if parts else "")


def _find(sections: list[list[str]], name: str) -> int:
    key = name.casefold()
    return next((i for i, (n, _) in enumerate(sections) if n.casefold() == key), -1)


def set_section(text: str, name: str, body: str) -> tuple[str, str]:
    """Replace (or create, at the end) section `name`; empty `body` removes it.
    Returns (new note, what happened: "saved" | "removed")."""
    name = section_name(name)
    head, sections = split(text)
    body = (body or "").strip()
    i = _find(sections, name)
    if not body:
        if i < 0:
            raise ValueError(f"no section {name!r} in your note (`mrgr notes` shows it)")
        del sections[i]
        return join(head, sections), "removed"
    if i < 0:
        sections.append([name, body])
    else:
        sections[i][1] = body
    return join(head, sections), "saved"


def append_line(text: str, name: str, line: str) -> str:
    """Add `line` at the end of section `name` (created at the end of the note if missing)."""
    name = section_name(name)
    line = (line or "").strip()
    if not line:
        raise ValueError("nothing to append")
    head, sections = split(text)
    i = _find(sections, name)
    if i < 0:
        sections.append([name, line])
    else:
        sections[i][1] = f"{sections[i][1]}\n{line}".strip()
    return join(head, sections)
