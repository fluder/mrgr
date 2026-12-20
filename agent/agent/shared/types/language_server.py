from typing import Optional

from pydantic import BaseModel, Field

from common import Observable


class LanguageServerInfo(Observable):
    """Catalog entry for a language server that can be installed (a mason-registry LSP package)."""

    id: str = Field(default="")  # mason package name, e.g. "pyright"
    name: str = Field(default="")  # = id
    version: str = Field(default="")
    description: str = Field(default="")
    homepage: str = Field(default="")
    languages: list[str] = Field(default_factory=list)  # e.g. ["Python"]
    # npm | pypi | golang | cargo | gem | github | other
    source: str = Field(default="")
    # False: unsupported source or no asset for this platform (see unsupported_reason).
    installable: bool = Field(default=True)
    unsupported_reason: Optional[str] = Field(default=None)


class LanguageServerAttempt(BaseModel):
    """One start of a language server process in a project. Times are UTC ISO strings."""

    started_at: str = ""
    command: list[str] = Field(default_factory=list)  # argv (the environment is not logged)
    cwd: str = ""
    ready_at: Optional[str] = None  # initialize answered
    ended_at: Optional[str] = None
    # How it ended: "exited with code 1", "killed by signal SIGKILL", "initialize failed: ...", "stopped".
    end: Optional[str] = None
    stderr: str = ""  # tail of its stderr
    stderr_truncated: bool = False
    stdout: str = ""  # tail of its stdout lines that are not LSP messages (e.g. an error before it exits)
    stdout_truncated: bool = False
    # Its window/logMessage + window/showMessage lines ("[info] ..."), tail; many servers log only there.
    messages: str = ""
    messages_truncated: bool = False


class LanguageServerLog(BaseModel):
    """Everything kept about a language server of a project, fetched on demand (not part of the synced state).
    ``attempts`` are newest first."""

    server_id: str
    name: str = ""
    status: str = ""
    error: Optional[str] = None
    version: Optional[str] = None
    install_log: str = ""  # output of the last install (kept on disk)
    attempts: list[LanguageServerAttempt] = Field(default_factory=list)
