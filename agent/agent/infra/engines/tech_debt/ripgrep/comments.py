"""Comment-syntax helpers for reading and writing TODO/FIXME markers in source files."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

MARKER_RE = re.compile(r"\b(TODO|FIXME)\b")
# Noise between the marker and the description: "(author)", ":", "-", whitespace.
_PREFIX_RE = re.compile(r"^\s*(?:\([^)]*\))?\s*[:\-]?\s*")

@dataclass(frozen=True)
class CommentStyle:
    prefix: str  # used when inserting a new comment
    suffix: str = ""
    openers: tuple[str, ...] = ()  # recognised comment openers (for parsing)


_HASH = CommentStyle("# ", "", ("#",))
_SLASH = CommentStyle("// ", "", ("//", "/*", "*"))
_CSS = CommentStyle("/* ", " */", ("/*", "*"))
_HTML = CommentStyle("<!-- ", " -->", ("<!--",))
_SFC = CommentStyle("<!-- ", " -->", ("<!--", "//", "/*", "*"))  # vue / svelte
_DASH = CommentStyle("-- ", "", ("--", "/*", "*"))
_PERCENT = CommentStyle("% ", "", ("%",))
_JINJA = CommentStyle("{# ", " #}", ("{#", "#"))
_LISP = CommentStyle(";; ", "", (";",))
_PHP = CommentStyle("// ", "", ("//", "#", "/*", "*"))
_GENERIC = CommentStyle("# ", "", ("#", "//", "/*", "*", "--", "<!--", "{#"))

_EXT_STYLES: dict[str, CommentStyle] = {}
for _style, _exts in (
    (_HASH, "py pyi pyx sh bash zsh fish rb pl pm r yml yaml toml conf cfg ini env tf hcl nix ps1 cmake mk"
            " dockerfile gitignore dockerignore editorconfig properties"),
    (_SLASH, "js mjs cjs jsx ts mts cts tsx go rs java kt kts scala c h cc cpp cxx hpp hh cs swift dart"
             " groovy gradle proto scss sass less jsonc json5 zig sol m mm"),
    (_CSS, "css"),
    (_HTML, "html htm xml svg xhtml md markdown"),
    (_SFC, "vue svelte astro"),
    (_DASH, "sql lua hs elm ada"),
    (_PERCENT, "tex sty erl hrl"),
    (_JINJA, "j2 jinja jinja2"),
    (_LISP, "clj cljs cljc edn lisp el scm rkt"),
    (_PHP, "php"),
):
    for _ext in _exts.split():
        _EXT_STYLES[_ext] = _style
_NAME_STYLES = {"dockerfile": _HASH, "makefile": _HASH, "gnumakefile": _HASH, "jenkinsfile": _SLASH}

BLOCK_CLOSERS = {"/*": "*/", "<!--": "-->", "{#": "#}"}


def style_for(file: str, *, strict: bool = False) -> CommentStyle:
    name = os.path.basename(file).lower()
    style = _NAME_STYLES.get(name) or _NAME_STYLES.get(name.split(".", 1)[0])
    if style is None:
        ext = name.rsplit(".", 1)[-1] if "." in name else name.lstrip(".")
        style = _EXT_STYLES.get(ext)
    if style is None:
        if strict:
            raise ValueError(f"unknown comment syntax for {file!r}")
        return _GENERIC
    return style


def find_opener(line: str, before: int, style: CommentStyle) -> tuple[int, str] | None:
    """Locate the comment opener that precedes column *before* on *line*.
    Returns (index, opener) or None if the marker isn't inside a comment."""
    head = line[:before]
    best: tuple[int, int, str] | None = None  # (end, -len, opener)
    for op in style.openers:
        if op == "*":
            # Block-comment continuation line (" * TODO ..."): only at line start.
            stripped = head.lstrip()
            idx = len(head) - len(stripped) if stripped.startswith("*") else -1
        else:
            idx = head.rfind(op)
        if idx < 0:
            continue
        cand = (idx + len(op), len(op), op)
        # Prefer the opener closest to the marker; on ties the longest ("<!--" over "--").
        if best is None or cand[:2] > best[:2]:
            best = cand
    if best is None:
        return None
    end, length, op = best
    return end - length, op


def is_comment_line(line: str, style: CommentStyle) -> bool:
    s = line.strip()
    return bool(s) and any(s.startswith(op) for op in style.openers)


def header_end(lines: list[str], style: CommentStyle) -> int:
    """Number of leading lines forming the file's comment header. The header
    only counts if it's followed by a blank line (or EOF); otherwise the
    comments belong to the code right below them."""
    i = 0
    while i < len(lines) and (
        (i == 0 and lines[0].startswith("#!")) or is_comment_line(lines[i], style)
    ):
        i += 1
    if i == 0 or (i < len(lines) and lines[i].strip()):
        return 0
    return i


def split_marker_line(text: str, closer: str | None = None) -> tuple[str, str, str, str] | None:
    """Split a TODO line into (head_incl_marker, prefix, description, tail).
    *closer* is the closer of the block comment holding the marker (see
    closer_at); the description ends there. Line comments have no closer."""
    m = MARKER_RE.search(text)
    if not m:
        return None
    rest = text[m.end():]
    prefix = _PREFIX_RE.match(rest).group(0)
    body = rest[len(prefix):]
    tail = ""
    idx = body.find(closer) if closer else -1
    if idx >= 0:
        # Keep whitespace before the closer as part of the tail.
        cut = len(body[:idx].rstrip())
        body, tail = body[:cut], body[cut:]
    return text[:m.end()], prefix, body.strip(), tail


def newline_of(lines: list[str]) -> str:
    for line in lines:
        if line.endswith("\r\n"):
            return "\r\n"
        if line.endswith("\n"):
            return "\n"
    return "\n"


def strip_eol(line: str) -> tuple[str, str]:
    for eol in ("\r\n", "\n", "\r"):
        if line.endswith(eol):
            return line[: -len(eol)], eol
    return line, ""



def validate_description(description: str, closer: str | None) -> str:
    """Return *description* stripped, or raise if it can't live inside a
    single-line comment: it must be non-empty, contain no line breaks (anything
    after one would become code), and not contain the comment's *closer*."""
    description = (description or "").strip()
    if not description:
        raise ValueError("description is required")
    # splitlines() covers \n, \r and the other separators some languages treat
    # as line terminators (e.g. U+2028 ends a // comment in JavaScript).
    if len(description.splitlines()) > 1:
        raise ValueError("description must be a single line")
    if closer and closer in description:
        raise ValueError(f"description must not contain {closer!r}")
    return description


def closer_at(text: str, style: CommentStyle) -> str | None:
    """Closer of the block comment holding the marker on *text*, if any."""
    m = MARKER_RE.search(text)
    found = find_opener(text, m.start(), style) if m else None
    return BLOCK_CLOSERS.get(found[1]) if found else None


# ── line edits (pure functions over a file's lines, each keeping its EOL) ────

def insert_marker(lines: list[str], line: int, tag: str, description: str, style: CommentStyle) -> int:
    """Insert a marker comment into *lines* in place; returns its 0-based index.
    ``line == 0`` adds it to the file header (whole-file item); otherwise the
    comment lands on *line*, directly above the code currently at that line."""
    nl = newline_of(lines)
    if lines and not lines[-1].endswith(("\n", "\r")):
        lines[-1] += nl  # so inserted lines never merge with the last line
    indent = ""
    header = header_end(lines, style) if line == 0 else 0
    if line == 0 and header:
        idx = header  # append to the existing header, before its closing blank line
    elif line == 0:
        idx = 1 if lines and lines[0].startswith("#!") else 0
        if idx < len(lines) and re.match(r"^#.*coding[:=]", lines[idx]):
            idx += 1  # keep a python encoding declaration in place
    else:
        idx = min(line - 1, len(lines))
        target = lines[idx] if idx < len(lines) else ""
        if target.strip():
            indent = target[: len(target) - len(target.lstrip(" \t"))]
    lines.insert(idx, f"{indent}{style.prefix}{tag}: {description}{style.suffix}{nl}")
    if line == 0 and idx + 1 < len(lines) and lines[idx + 1].strip():
        lines.insert(idx + 1, nl)  # blank line closes the header
    return idx


def rewrite_marker(text: str, old_tag: str, tag: str, description: str, closer: str | None) -> str:
    """Return marker line *text* (without EOL) with a new tag and description."""
    head, prefix, _, tail = split_marker_line(text, closer)
    head = head[: -len(old_tag)] + tag
    return f"{head}{prefix or ': '}{description}{tail}"


def remove_marker(lines: list[str], idx: int, style: CommentStyle, *, file_level: bool) -> None:
    """Remove the marker at *idx* in place: the whole line if it only held the
    comment, otherwise just the TODO part of the line."""
    text, eol = strip_eol(lines[idx])
    replacement = _strip_marker(text, style)
    if replacement is not None:
        lines[idx] = replacement + eol
        return
    del lines[idx]
    # Drop the header's trailing blank line if the header is now empty.
    start = 1 if lines and lines[0].startswith("#!") else 0
    if file_level and idx == start and idx < len(lines) and not lines[idx].strip():
        del lines[idx]


def _strip_marker(text: str, style: CommentStyle) -> str | None:
    """*text* with the marker comment removed, or None to delete the whole line."""
    m = MARKER_RE.search(text)
    found = find_opener(text, m.start(), style)
    if found is None:
        return text[: m.start()].rstrip() or None
    op_idx, op = found
    closer = BLOCK_CLOSERS.get(op)
    closer_idx = text.find(closer, m.end()) if closer else -1
    after_closer = text[closer_idx + len(closer):] if closer_idx >= 0 else ""
    code = text[:op_idx]
    if text[op_idx + len(op): m.start()].strip():
        # Comment has other content before the marker ("# NOTE: x TODO: y"): cut at the marker.
        kept = text[: m.start()].rstrip()
        return kept + (f" {closer}{after_closer}" if closer_idx >= 0 else "")
    if closer and closer_idx < 0:
        # Multi-line block comment opened on this line: keep the opener.
        return text[: m.start()].rstrip()
    if not code.strip():
        return after_closer if after_closer.strip() else None
    return code.rstrip() + (f" {after_closer.lstrip()}" if after_closer.strip() else "")
