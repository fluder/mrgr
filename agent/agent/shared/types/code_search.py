from __future__ import annotations

from pydantic import BaseModel, Field


class TextMatch(BaseModel):
    """A line of a file that contains the query. ``line`` and ``column`` are 1-based;
    ``length`` is the match's length in characters, ``preview`` the line (trimmed to a sane width)."""
    file: str
    line: int
    column: int = 1
    length: int = 0
    preview: str = ""


class SymbolMatch(BaseModel):
    """A definition a language server knows (LSP workspace/symbol): ``kind`` is the LSP SymbolKind number,
    ``kind_name`` its lower-case name ("class", "function", ...); ``line``/``column`` are 1-based."""
    name: str
    kind: int = 0
    kind_name: str = ""
    container: str = ""
    file: str
    line: int = 1
    column: int = 1
    server_id: str = ""


class CodeSearchResult(BaseModel):
    """What a global code search found; paths are project-relative and "/"-separated.
    ``symbols`` (language server definitions, best first) come before the ``text`` matches."""
    query: str
    symbols: list[SymbolMatch] = Field(default_factory=list)
    text: list[TextMatch] = Field(default_factory=list)
    # True when the search stopped at its match limit.
    truncated: bool = False


class CodeLink(BaseModel):
    """What a piece of agent text (inline code or a Markdown link target) refers to.
    ``file`` is set when exactly one project file matches (``line`` when the text had ``:line``);
    with several matches ``file`` is None and ``matches`` tells how many (the UI opens search)."""
    text: str
    file: str | None = None
    line: int | None = None
    matches: int = 0


class CodeDiagnostic(BaseModel):
    """An error or warning a language server reports for a file (LSP textDocument/publishDiagnostics).
    Lines and columns are 1-based; columns count UTF-16 code units, as Monaco does. ``severity``: 1 error,
    2 warning, 3 info, 4 hint (LSP DiagnosticSeverity). ``code`` is the server's number (TypeScript: 2307, ...)."""
    line: int
    column: int
    end_line: int
    end_column: int
    severity: int = 1
    code: int = 0
    message: str = ""
    source: str = ""
