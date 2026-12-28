"""The `jj` command line: JJManager maps each jj command the engine uses to a typed method
(arguments built from Python values, output parsed into them). run() is the raw process call
under it; nothing else in the engine runs jj directly."""
from __future__ import annotations

import asyncio
import base64
import json
import math
import os
import pty
import re
import signal
import time
from dataclasses import dataclass, field
from typing import Callable, Optional

import agent.settings as settings
from common import mask_url_credentials
from agent.log import git as logger
from agent.infra.engines.repository.jj.queue import in_write_job
from agent.shared.types.repository import ChangeEntry, ChangeMarker, ChangeType, ReadOnlyViewError, RepositoryChange
from common.tracing import traced


class JJError(RuntimeError):
    def __init__(self, args: list[str], code: int, stderr: str, program: str = "jj") -> None:
        self.cmd = args
        self.code = code
        self.stderr = stderr
        super().__init__(f"{program} {' '.join(args)} failed ({code}): {stderr.strip()}")

    @property
    def stale(self) -> bool:
        return "working copy is stale" in self.stderr


# Field / record separators used in templates (never appear in commit metadata).
FS = "\x1f"
RS = "\x1e"


_Q_ESCAPES = {'"': '\\"', "\\": "\\\\", "\t": "\\t", "\r": "\\r", "\n": "\\n", "\0": "\\0"}


def _q(value: str) -> str:
    """Quote a value as a jj revset / fileset / template string literal.

    jj's string escapes are only \\" \\\\ \\t \\r \\n \\0 \\e \\xHH (no \\u): non-ASCII stays as is
    (json.dumps would write \\u00e4, a syntax error for jj); other control characters become \\xHH."""
    out = []
    for ch in value:
        esc = _Q_ESCAPES.get(ch)
        if esc is None and (ord(ch) < 0x20 or ord(ch) == 0x7F):
            esc = f"\\x{ord(ch):02x}"
        out.append(esc or ch)
    return '"' + "".join(out) + '"'


# Revisions, for JJManager's revset arguments: values go into expressions only through these.
# Combine them with jj's operators in f-strings (f"{commit(c)}-", f"{bookmark(b)}..{commit(c)}").
_COMMIT_ID = re.compile(r"[0-9a-f]+")
_CHANGE_ID = re.compile(r"[k-z]+")


def commit(commit_id: str) -> str:
    """The commit with this id (full or unique prefix). jj raises if none or several match."""
    if not _COMMIT_ID.fullmatch(commit_id or ""):
        raise ValueError(f"not a commit id: {commit_id!r}")
    return f"exactly(commit_id({commit_id}), 1)"


def change(change_id: str) -> str:
    """The visible commit of this change (full or unique prefix). jj raises if none or several match."""
    if not _CHANGE_ID.fullmatch(change_id or ""):
        raise ValueError(f"not a change id: {change_id!r}")
    return f"exactly(change_id({change_id}), 1)"


def bookmark(name: str) -> str:
    """A bookmark by name (any characters)."""
    return _q(name)


def remote_bookmark(name: str, remote: str) -> str:
    """A bookmark as it is on a remote."""
    return f"{_q(name)}@{_q(remote)}"


def working_copy(workspace: str) -> str:
    """A workspace's working-copy commit."""
    return _q(workspace) + "@"


def any_of(revs) -> str:
    """The union of revisions."""
    return " | ".join(revs)


def toml(value: str) -> str:
    """Quote a value for `--config NAME=VALUE` (TOML basic string)."""
    return json.dumps(value)


def fileset(paths: Optional[list[str]]) -> list[str]:
    """Positional fileset args matching paths (files or directories) relative to the workspace root."""
    if not paths:
        return []
    return [f"root:{_q(p.rstrip('/'))}" for p in paths]


# Process-wide caps on parallel jj processes (settings.JJ_MAX_PARALLEL_READS / _WRITES), two
# separate pools (a write never waits for a read slot, nor a read for a write slot); one pair of
# semaphores per event loop (a semaphore is bound to the loop it first waits in).
_slots: tuple[Optional[asyncio.AbstractEventLoop], Optional[asyncio.Semaphore], Optional[asyncio.Semaphore]] = (None, None, None)


def _slot() -> tuple[asyncio.Semaphore, str]:
    """The slot a jj call waits for: a write slot for a call of a write job (its own reads
    included), else a read slot."""
    global _slots
    loop = asyncio.get_running_loop()
    if _slots[0] is not loop:
        _slots = (loop, asyncio.Semaphore(settings.JJ_MAX_PARALLEL_READS), asyncio.Semaphore(settings.JJ_MAX_PARALLEL_WRITES))
    return (_slots[2], "write") if in_write_job() else (_slots[1], "read")


# Who follows the clone of a URL (whoever started it): git_clone() reports to it (pid of the jj
# process, phase, percent; see _read_progress()), looked up at each report.
clone_followers: dict[str, Callable[[int, str, Optional[int]], None]] = {}

_BAR_RE = re.compile(r"^\s*(\d+)% \[")
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_SKIPPED_BARS = 2  # the short bars jj draws before the objects received have at most 2 values


def _read_progress(fd: int, pid: int, progress: Callable, loop: asyncio.AbstractEventLoop) -> bytes:
    """Reads the terminal jj writes its stderr to until every writer closed it (runs in a thread).
    jj draws a progress bar only there: ' 42% [███  ]' lines, 0-99 % for the objects received,
    then (from a high value down) again for the deltas resolved; the bookmark / tag list that
    follows starts the checkout (no percent). Each bar starts after a cleared line; before the
    objects received jj draws one or two short ones (the remote's counting / compressing, e.g.
    0% 76%, then 71% 73%): the first bars of each are skipped. Reports them as
    progress(pid, phase, percent); returns the other lines (the stderr a pipe would have got)."""
    lines: list[str] = []
    rest, phase, last, drawn = "", "receiving", -1, 0
    try:
        while True:
            try:
                chunk = os.read(fd, 65536)
            except OSError:  # EIO: the process and its children closed the terminal
                break
            if not chunk:
                break
            *done, rest = re.split(r"[\r\n]", rest + chunk.decode(errors="replace"))
            for line in done:
                if "\x1b[2K" in line:  # a bar ends: the next one starts
                    drawn = 0
                line = _ANSI_RE.sub("", line)
                bar = _BAR_RE.match(line)
                if bar:
                    drawn += 1
                    if drawn <= _SKIPPED_BARS:
                        continue
                    percent = int(bar.group(1))
                    if phase == "receiving" and last >= 90 and percent < last:
                        phase = "resolving"
                    if percent != last:
                        last = percent
                        loop.call_soon_threadsafe(progress, pid, phase, percent)
                elif line.strip():
                    if phase != "checkout" and line.startswith(("bookmark:", "tag:")):
                        phase = "checkout"
                        loop.call_soon_threadsafe(progress, pid, phase, None)
                    lines.append(line)
    finally:
        os.close(fd)
    return "\n".join(lines + [rest]).encode()


async def _follow_terminal(spawn: asyncio.Task, master: int, tty: int, progress: Callable) -> bytes:
    """Reports the progress of the process spawn starts (its pid first) and returns its stderr, see
    _read_progress(). Goes on when the call is cancelled: a terminal nobody reads would keep the
    process from exiting."""
    try:
        proc = await spawn
    except Exception:  # noqa: BLE001 -- spawning failed: the call itself raises it
        os.close(master)
        return b""
    finally:
        os.close(tty)  # the child has its own: the terminal ends when the last writer closes it
    loop = asyncio.get_running_loop()
    reading = loop.run_in_executor(None, _read_progress, master, proc.pid, progress, loop)
    progress(proc.pid, "", None)
    return await reading


_releasing: set[asyncio.Task] = set()  # keeps _release_on_exit() tasks alive


async def _end_group(proc: asyncio.subprocess.Process) -> None:
    """Ends jj and the git and ssh below it (it leads its own group: start_new_session). SIGTERM
    first: git then removes its lock files and half a pack."""
    try:
        os.killpg(proc.pid, signal.SIGTERM)
        for _ in range(20):
            await asyncio.sleep(0.1)
            os.killpg(proc.pid, 0)  # raises when all of them are gone
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    await proc.wait()


async def _release_on_exit(spawn: asyncio.Task, slot: asyncio.Semaphore) -> None:
    """Frees the slot of a cancelled call once its process exits (its output is read and dropped:
    a full pipe would keep it from exiting)."""
    try:
        proc = await spawn
        await proc.communicate()
    except Exception:  # noqa: BLE001 -- spawning failed: nothing runs
        pass
    finally:
        slot.release()


async def run(*args, **kwargs) -> tuple[str, str]:
    """Run `jj -R repo args...` (no -R when repo is None) and return (stdout, stderr).
    Raises JJError on failure."""
    try:
        return await _run(*args, **kwargs)
    except JJError as e:
        # Commits are stored with 1-second timestamps: redoing an operation right after it
        # was rolled back (op restore) recreates a byte-identical commit, which jj refuses.
        # The failed command changed nothing, so retry once in the next second.
        if "Newly-created commit" not in e.stderr or "already exists" not in e.stderr:
            raise
        await asyncio.sleep(1.1)
        return await _run(*args, **kwargs)


@traced(attrs=lambda repo, *args, **kw: {"jj.command": " ".join(a for a in args[:2] if not a.startswith("-")), "jj.repo": repo or ""})
async def _run(
    repo: Optional[str],
    *args: str,
    config: Optional[dict[str, str]] = None,
    timeout: Optional[float] = None,
    ignore_working_copy: bool = False,
    at_op: Optional[str] = None,
    no_integrate: bool = False,
    cwd: Optional[str] = None,
    env: Optional[dict[str, str]] = None,
    ok_codes: tuple[int, ...] = (),
    bytes: bool = False,
    git_dir: Optional[str] = None,
    progress: Optional[Callable[[int, str, Optional[int]], None]] = None,
) -> tuple[str, str]:
    """ok_codes: non-zero exit codes that are an answer, not a failure (returned, not raised,
    so the span isn't an error). at_op: load the repository at that operation (implies
    --ignore-working-copy); no_integrate: an operation the command makes is left out of the
    operation log (jj reports its id on stderr, see off_log_op()). bytes: stdout is returned
    as raw bytes, not decoded. git_dir: run `git args...` on that git folder instead of jj (only
    env, timeout, ok_codes and bytes apply). timeout=math.inf: no timeout. progress: stderr goes to
    a terminal and the progress jj draws there is reported through it (see _read_progress())."""
    extra_env = env
    # ui.quiet=false: jj's messages (e.g. the id `jj new` reports) can't be silenced by user or repo config.
    argv = ["--no-pager", "--color=never", "--config", "ui.quiet=false"] + (["-R", repo] if repo else [])
    if ignore_working_copy:
        argv.append("--ignore-working-copy")
    if at_op:
        argv += ["--at-op", at_op]
    if no_integrate:
        argv.append("--no-integrate-operation")
    for k, v in (config or {}).items():
        argv += ["--config", f"{k}={v}"]
    program = "git" if git_dir else "jj"
    if git_dir:
        argv = [f"--git-dir={git_dir}"]
    argv += list(args)
    env = {**os.environ, "JJ_EDITOR": "true", "EDITOR": "true", "GIT_TERMINAL_PROMPT": "0", **(extra_env or {})}
    # jj's git backend needs git >= 2.42; the image builds one into /usr/local/bin.
    env["PATH"] = "/usr/local/bin:" + env.get("PATH", "/usr/bin:/bin")
    # A call holds its slot only while its process runs (no other jj call is awaited inside, so
    # chained calls and write jobs waiting for other queues can't deadlock); the timeout counts
    # from the process start.
    slot, kind = _slot()
    if slot.locked():
        waited = time.monotonic()
        await slot.acquire()
        logger.debug("jj %s waited %.0f ms for a %s slot", " ".join(a for a in args[:2] if not a.startswith("-")),
                     (time.monotonic() - waited) * 1000, kind)
    else:
        await slot.acquire()
    released = False
    try:
        master, tty = pty.openpty() if progress else (None, None)
        # The spawn is never cancelled: asyncio can wait forever for the pipes of a process whose
        # start was cancelled (the call would neither end nor free its slot).
        spawn = asyncio.ensure_future(asyncio.create_subprocess_exec(
            "git" if git_dir else settings.JJ_BINARY, *argv,
            cwd=cwd or (repo if repo and os.path.isdir(repo) else None),
            stdout=asyncio.subprocess.PIPE,
            stderr=tty if progress else asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
            env=env,
            start_new_session=True,
        ))
        reader = asyncio.ensure_future(_follow_terminal(spawn, master, tty, progress)) if progress else None
        proc = await asyncio.shield(spawn)
        limit = None if timeout == math.inf else (timeout or settings.JJ_TIMEOUT)
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=limit)
            if reader:
                err = await asyncio.shield(reader)
        except asyncio.TimeoutError:
            await _end_group(proc)
            raise JJError(list(args), -1, f"timed out after {limit}s", program) from None
    except asyncio.CancelledError:
        # Cancelled while its process starts or runs (it is not cut off): the slot frees when it exits.
        task = asyncio.get_running_loop().create_task(_release_on_exit(spawn, slot))
        _releasing.add(task)
        task.add_done_callback(_releasing.discard)
        released = True
        raise
    finally:
        if not released:
            slot.release()
    stdout = out if bytes else out.decode(errors="replace")
    stderr = err.decode(errors="replace")
    if proc.returncode != 0 and proc.returncode not in ok_codes:
        said = mask_url_credentials(f"{' '.join(args)} -> {proc.returncode}: {stderr.strip()}")
        logger.debug("jj %s", re.sub(r"(://[^\s'\"?]*)\?[^\s'\"]*", r"\1?***", said))
        raise JJError(list(args), proc.returncode, stderr, program)
    return stdout, stderr


_OFF_LOG_RE = re.compile(r"--no-integrate-operation was requested: (\w+)")


def off_log_op(stderr: str) -> str:
    """Id of the operation a --no-integrate-operation command left out of the log ("" when it
    made none: a read)."""
    m = _OFF_LOG_RE.search(stderr)
    return m.group(1) if m else ""


@dataclass
class OpPin:
    """Runs every command of the JJManagers sharing it at one operation (--at-op).
    op: the operation read (a trial moves it to each operation it makes).
    off_log: False = read-only view; True = trial, writes stay off the operation log.
    start: a trial's operation at start or last integrate().
    parent: the trial this one was made from (integrate() continues it).
    owners: a trial's write queues (its descriptor's, and those of the others it writes to):
        integrate() publishes on them."""
    op: str
    off_log: bool = False
    start: str = ""
    parent: Optional["OpPin"] = None
    owners: tuple = ()


_CREATED_RE = re.compile(r"Created new commit (\S+) (\S+)")


_SUMMARY_TYPES = {
    "A": ChangeType.ADDED,
    "M": ChangeType.MODIFIED,
    "D": ChangeType.DELETED,
    "C": ChangeType.ADDED,
}
# diff_stat(): the changed files (status, source path, path), then their line counts (path,
# added, removed); records end with \x1e, fields split by \x1f, the two lists by \x1d.
_STAT_TEMPLATE = (
    'self.diff().files().map(|e| e.status_char() ++ "\\x1f" ++ e.source().path() ++ "\\x1f" ++ e.path()'
    ' ++ "\\x1e").join("") ++ "\\x1d" ++ self.diff().stat().files().map(|f| f.path() ++ "\\x1f"'
    ' ++ f.lines_added() ++ "\\x1f" ++ f.lines_removed() ++ "\\x1e").join("")'
)
_RENAME_RE = re.compile(r"^(?P<pre>.*)\{(?P<old>.*) => (?P<new>.*)\}(?P<post>.*)$")


def _rename_path(m: re.Match, side: str) -> str:
    return (m.group("pre") + m.group(side) + m.group("post")).replace("//", "/").lstrip("/")


def parse_summary(text: str) -> list[tuple[ChangeType, str]]:
    """Parse `jj diff --summary` lines into (type, path) pairs. A rename is reported as its old
    path DELETED + its new path ADDED (jj also calls an add and a similar delete in different
    commits of a range a rename: both paths must stay visible, and be staged / landed); a copy
    is its new path ADDED."""
    result: list[tuple[ChangeType, str]] = []
    for line in text.splitlines():
        if len(line) < 3 or line[1] != " ":
            continue
        kind, path = line[0], line[2:]
        m = _RENAME_RE.match(path)
        if m:
            if kind == "R":
                result.append((ChangeType.DELETED, _rename_path(m, "old")))
            result.append((ChangeType.ADDED, _rename_path(m, "new")))
            continue
        result.append((_SUMMARY_TYPES.get(kind, ChangeType.MODIFIED), path))
    return result


def parse_git_stat(text: str) -> list[tuple[ChangeType, str, int, int]]:
    """(type, path, lines added, lines removed) per file of `jj diff --git` output, as
    diff_stat() gives them for a revision: a rename is its old path DELETED + its new path ADDED,
    a copy ADDED; a binary file counts no lines."""
    files: list[list] = []  # [status, source, path, added, removed]
    current: Optional[list] = None
    in_hunk = False
    for line in text.split("\n"):
        if line.startswith("diff --git a/"):
            # jj does not quote paths: both halves are the same path unless renamed / copied
            # (then the "rename / copy from / to" lines below give them).
            half = line[len("diff --git a/"):]
            path = half[:(len(half) - len(" b/")) // 2]
            current = ["M", path, path, 0, 0]
            files.append(current)
            in_hunk = False
        elif current is None:
            continue
        elif in_hunk:
            if line[:1] == "+":
                current[3] += 1
            elif line[:1] == "-":
                current[4] += 1
        elif line.startswith("@@"):
            in_hunk = True
        elif line.startswith("new file mode "):
            current[0] = "A"
        elif line.startswith("deleted file mode "):
            current[0] = "D"
        elif line.startswith(("rename from ", "copy from ")):
            current[0], current[1] = line[0].upper(), line.split(" from ", 1)[1]  # R / C
        elif line.startswith(("rename to ", "copy to ")):
            current[2] = line.split(" to ", 1)[1]
    result: list[tuple[ChangeType, str, int, int]] = []
    for kind, source, path, added, removed in files:
        if kind == "R":
            result.append((ChangeType.DELETED, source, 0, 0))
        result.append((_SUMMARY_TYPES.get(kind, ChangeType.ADDED if kind == "R" else ChangeType.MODIFIED),
                       path, added, removed))
    return result


def split_git_diff(text: str) -> list[tuple[list[tuple[ChangeType, str, int, int]], str]]:
    """`jj diff --git` output file by file: (its parse_git_stat() entries, its part of the text)."""
    return [(parse_git_stat(part), part) for part in re.split(r"^(?=diff --git a/)", text, flags=re.M) if part]


def to_changes(
    entries: list[tuple[ChangeType, str]],
    marker: ChangeMarker,
    root: Optional[str] = None,
) -> list[RepositoryChange]:
    result = []
    for type_, path in entries:
        mtime = 0.0
        if root:
            try:
                mtime = os.stat(os.path.join(root, path)).st_mtime
            except OSError:
                pass
        m = ChangeMarker.UNTRACKED if (marker == ChangeMarker.UNSTAGED and type_ == ChangeType.ADDED) else marker
        result.append(RepositoryChange(path=path, entries=[ChangeEntry(marker=m, type=type_)], last_modified=mtime))
    return result


_RESOLVE_LINE_RE = re.compile(r"^(.*?)\s+\d+-sided conflict\b.*$")


def parse_resolve_list(text: str) -> list[str]:
    """Paths from `jj resolve --list` (each line: `<path> <description>`). jj pads paths to a
    column, but a long path gets a single space before its description ("2-sided conflict
    including …"), so the path is cut at the description, not at the padding."""
    paths = []
    for line in text.splitlines():
        line = line.rstrip()
        if not line:
            continue
        m = _RESOLVE_LINE_RE.match(line)
        paths.append(m.group(1) if m else re.split(r"\s{2,}", line, maxsplit=1)[0])
    return paths


_NOW_AT_RE = re.compile(r"Working copy\s+\(@\) now at: (\S+) (\S+)")
_DUPLICATED_RE = re.compile(r"Duplicated (\S+) as (\S+) (\S+)")

# Repos written before hand-in state moved out of the repository: every agent commit carried a
# "Mrgr-Session: <id>" trailer. Read-side only: it is stripped from descriptions.
_LEGACY_SESSION_TRAILER = "Mrgr-Session:"

_COMMIT_FIELDS = (
    'change_id ++ "\\x1f" ++ commit_id ++ "\\x1f" ++ description ++ "\\x1f" ++ author.name() ++ "\\x1f" '
    '++ author.email() ++ "\\x1f" ++ author.timestamp().format("%s") ++ "\\x1f" ++ committer.name() ++ "\\x1f" '
    '++ committer.email() ++ "\\x1f" ++ committer.timestamp().format("%s") ++ "\\x1f" '
    '++ parents.map(|c| c.commit_id()).join(",") ++ "\\x1f" ++ if(conflict, "1", "0") ++ "\\x1f" '
    '++ self.diff().summary()'
)
_COMMIT_T = _COMMIT_FIELDS + ' ++ "\\x1e"'


@dataclass
class JJCommit:
    """A commit as `jj log` reports it."""
    change_id: str
    commit_id: str
    description: str
    author_name: str = ""
    author_email: str = ""
    author_time: int = 0
    committer_name: str = ""
    committer_email: str = ""
    committer_time: int = 0
    parents: list[str] = field(default_factory=list)  # parent commit ids
    conflict: bool = False                            # carries a jj conflict
    summary: list[tuple[ChangeType, str]] = field(default_factory=list)  # its own diff

    @property
    def empty(self) -> bool:
        return not self.summary


@dataclass
class JJDuplicate:
    """One copy made by `jj duplicate` (short ids, as jj reports them)."""
    source_commit: str
    change_id: str
    commit_id: str


def _clean_description(description: str) -> str:
    """A commit description without the legacy Mrgr-Session trailer."""
    lines = description.rstrip("\n").split("\n")
    return "\n".join(l for l in lines if not l.startswith(_LEGACY_SESSION_TRAILER)).strip()


def _parse_commits(out: str) -> list[JJCommit]:
    result = []
    for rec in out.split(RS):
        if not rec.strip():
            continue
        f = rec.lstrip("\n").split(FS)
        if len(f) < 12:
            continue
        result.append(JJCommit(
            change_id=f[0], commit_id=f[1], description=_clean_description(f[2]),
            author_name=f[3], author_email=f[4], author_time=int(f[5] or 0),
            committer_name=f[6], committer_email=f[7], committer_time=int(f[8] or 0),
            parents=[p for p in f[9].split(",") if p], conflict=f[10] == "1",
            summary=parse_summary(f[11]),
        ))
    return result


class JJManager:
    """jj commands for one repository, run from `path` (the repo root, or a workspace folder;
    None: no repository, e.g. for a clone). folder: the workspace folder its wc=True commands run
    in (default: path). config: `--config` values for every command (e.g. the author identity
    of an agent's commits).

    Revisions and revsets are given as jj expressions, built with commit(), change(), bookmark(),
    working_copy() and jj's operators. Commands
    take wc: True = record the folder's working copy first and update it after (jj's default);
    False = --ignore-working-copy (the graph only). pin: run every command at an operation
    (see OpPin; wc is then ignored)."""

    def __init__(self, path: Optional[str], config: Optional[dict[str, str]] = None,
                 pin: Optional[OpPin] = None, folder: Optional[str] = None) -> None:
        self.path = path
        self.config = config
        self.pin = pin
        self.folder = folder

    # -- reading the graph ---------------------------------------------------------------------

    async def commits(self, revset: str, limit: Optional[int] = None) -> list[JJCommit]:
        """The commits of revset, newest first (limit: only the first n)."""
        lim = ["--limit", str(limit)] if limit is not None else []
        out, _ = await self._jj("log", "-r", revset, *lim, "--no-graph", "-T", _COMMIT_T)
        return _parse_commits(out)

    async def tagged_commits(self, tags: dict[str, str]) -> list[tuple[JJCommit, list[str]]]:
        """The commits of several revsets in one `jj log`: each commit of their union, newest
        first, with the keys of the revsets it is in.

        :param tags: {key: revset}."""
        if not tags:
            return []
        marks = " ++ ".join(f"if(self.contained_in({_q(rs)}), {_q(key + chr(10))})" for key, rs in tags.items())
        template = f'{_COMMIT_FIELDS} ++ "\\x1f" ++ {marks} ++ "\\x1e"'
        union = any_of(f"({rs})" for rs in tags.values())
        out, _ = await self._jj("log", "-r", union, "--no-graph", "-T", template)
        result = []
        for rec in out.split(RS):
            if not rec.strip():
                continue
            fields, _, marked = rec.rpartition(FS)
            commits = _parse_commits(fields + RS)
            if commits:
                result.append((commits[0], [k for k in marked.split("\n") if k]))
        return result

    async def ids(self, revset: str, kind: str = "commit_id") -> list[str]:
        """Commit ids (kind "commit_id") or change ids ("change_id") of revset, newest first."""
        if kind not in ("commit_id", "change_id"):
            raise ValueError(f"unknown id kind {kind!r}")
        out, _ = await self._jj("log", "-r", revset, "--no-graph", "-T", f'{kind} ++ "\\n"')
        return [x for x in out.split() if x]

    async def id(self, revset: str, kind: str = "commit_id") -> str:
        """The id of revset's newest commit ("" when it is empty)."""
        found = await self.ids(revset, kind)
        return found[0] if found else ""

    async def conflict_states(self, frm: str, to: str) -> list[tuple[str, bool]]:
        """(commit id, carries a jj conflict) of two revisions, in one `jj log`. Fewer or more
        than two when a revision isn't exactly one commit."""
        fields = 'commit_id ++ "\\x1f" ++ if(conflict, "1", "0") ++ "\\n"'
        marks = " ++ ".join(f'if(self.contained_in({_q(rev)}), "{i}" ++ {fields})' for i, rev in enumerate((frm, to)))
        out, _ = await self._jj("log", "-r", any_of((f"({frm})", f"({to})")), "--no-graph", "-T", marks)
        found = [line[1:].split(FS) for line in sorted(out.splitlines(), key=lambda line: line[0])]
        return [(commit_id, conflict == "1") for commit_id, conflict in found]

    async def count(self, revset: str) -> int:
        out, _ = await self._jj("log", "-r", revset, "--no-graph", "-T", '"x"')
        return len(out.strip())

    async def exists(self, revset: str) -> bool:
        return await self.count(revset) > 0

    async def op_head(self) -> str:
        """Id of the repository's last operation."""
        out, _ = await self._jj("op", "log", "-n", "1", "--no-graph", "-T", "id")
        return out.strip()

    # -- operations, config, remote ------------------------------------------------------------

    async def op_integrate(self, op: str) -> None:
        """Add an operation made with --no-integrate-operation to the operation log.
        Check op_head() first: if the log moved on, jj merges and changes may diverge."""
        await self._write("op", "integrate", op)

    # -- reading files -------------------------------------------------------------------------

    async def file_show(self, rev: str, path: str, max_size: int | None = None, bytes: bool = False) -> str:
        """A file's content at rev, or its bytes as base64 when `bytes` is set. Raises JJError
        (also for a missing file); files over `max_size` bytes raise ValueError."""
        out, _ = await self._jj("file", "show", "-r", rev, f"root-file:{_q(path)}", bytes=bytes)
        size = None if max_size is None else len(out) if bytes else len(out.encode())
        if size is not None and size > max_size:
            raise ValueError(f"File too large: {path} ({size} bytes, max {max_size})")
        return base64.b64encode(out).decode("ascii") if bytes else out

    async def file_read(self, rev: str, path: str, max_size: int | None = None, bytes: bool = False) -> tuple[str, bool]:
        """(content, exists) of a file at rev; a missing file or revision is ("", False). Any
        other failure raises. max_size / bytes: as for file_show."""
        try:
            return await self.file_show(f"present({rev})", path, max_size=max_size, bytes=bytes), True
        except JJError as e:
            if "No such path" in e.stderr or "didn't resolve to any revisions" in e.stderr \
                    or "fewer than the expected" in e.stderr:  # exactly() of commit() / change()
                return "", False
            raise

    async def file_list(self, rev: str) -> list[str]:
        """Tracked files of rev (paths from the repository root)."""
        out, _ = await self._jj("file", "list", "-r", rev, "-T", 'path ++ "\\n"')
        return [p for p in out.splitlines() if p]

    async def diff_stat(self, rev: Optional[str] = None, frm: Optional[str] = None,
                        to: Optional[str] = None) -> list[tuple[ChangeType, str, int, int]]:
        """(type, path, lines added, lines removed) of the files rev changes vs its parent, or
        that differ between two revisions (frm, to). Like parse_summary(): a rename is its old
        path DELETED + its new path ADDED, a copy ADDED."""
        if rev is None:
            # A template has no line counts between two revisions: one git diff gives them.
            out, _ = await self._jj("diff", "--from", frm, "--to", to, "--git")
            return parse_git_stat(out)
        out, _ = await self._jj("log", "-r", rev, "--no-graph", "-T", _STAT_TEMPLATE)
        entries, stats = out.split("\x1d", 1)
        counts = {}
        for rec in filter(None, stats.split("\x1e")):
            path, added, removed = rec.split("\x1f")
            counts[path] = (int(added), int(removed))
        result: list[tuple[ChangeType, str, int, int]] = []
        for rec in filter(None, entries.split("\x1e")):
            kind, source, path = rec.split("\x1f")
            if kind == "R":
                result.append((ChangeType.DELETED, source, 0, 0))
            added, removed = counts.get(path, (0, 0))
            result.append((_SUMMARY_TYPES.get(kind, ChangeType.ADDED if kind == "R" else ChangeType.MODIFIED),
                           path, added, removed))
        return result

    async def diff_summary(self, frm: str, to: str, paths: Optional[list[str]] = None) -> list[tuple[ChangeType, str]]:
        """(type, path) of the files that differ between two revisions (paths: only those)."""
        out, _ = await self._jj("diff", "--from", frm, "--to", to, "--summary", *fileset(paths))
        return parse_summary(out)

    async def diff_summary_git(self, git_dir: str, frm: str, to: str) -> list[tuple[ChangeType, str]]:
        """diff_summary() between two commit ids, read by git: without jj's search for renames,
        which compares every added file with every changed or deleted one. A renamed file is its
        old path DELETED + its new path ADDED, as in parse_summary(). Not for a commit with a jj
        conflict (git sees jj's own folders in it)."""
        out, _ = await run(None, "diff-tree", "-r", "-z", "--no-renames", "--name-status", frm, to, git_dir=git_dir)
        fields = out.split("\0")
        files = [(_SUMMARY_TYPES.get(kind, ChangeType.MODIFIED), path) for kind, path in zip(fields[::2], fields[1::2])]
        return sorted(files, key=lambda f: f[1].split("/"))  # jj's order: folder by folder

    async def diff_git(self, rev: Optional[str] = None, frm: Optional[str] = None, to: Optional[str] = None,
                       paths: Optional[list[str]] = None) -> str:
        """Git-format diff of one revision (rev) or between two (frm, to) (paths: only those)."""
        args = ["-r", rev] if rev is not None else ["--from", frm or "@-", "--to", to or "@"]
        out, _ = await self._jj("diff", *args, "--git", *fileset(paths))
        return out

    async def conflicts(self, rev: str) -> list[str]:
        """Files with a jj conflict at rev."""
        try:
            # Exit 2 = "No conflicts found": an answer (empty stdout), not an error.
            out, _ = await self._jj("resolve", "--list", "-r", rev, ok_codes=(2,))
        except JJError as e:
            if "No conflicts" in e.stderr:
                return []
            raise
        return parse_resolve_list(out)

    # -- rewriting commits ---------------------------------------------------------------------

    async def new(self, *parents: str, insert_after: Optional[str] = None, insert_before: Optional[str] = None,
                  message: Optional[str] = None, edit: bool = True, wc: bool = False) -> str:
        """A new empty commit (on parents, or inserted after / before a revision). edit: it
        becomes the working copy. Returns its change id (short) when jj reports it, else ""."""
        args = list(parents)
        if insert_after:
            args += ["--insert-after", insert_after]
        if insert_before:
            args += ["--insert-before", insert_before]
        if message is not None:
            args += ["-m", message]
        if not edit:
            args.append("--no-edit")
        _, err = await self._write("new", *args, wc=wc)
        m = _CREATED_RE.search(err) or _NOW_AT_RE.search(err)
        return m.group(1) if m else ""

    async def edit(self, rev: str) -> None:
        """Make rev the working copy (of the workspace at path)."""
        await self._write("edit", rev, wc=True)

    async def describe(self, rev: str, message: str, wc: bool = False) -> None:
        await self._write("describe", "-r", rev, "-m", message, wc=wc)

    async def reset_author(self, rev: str, wc: bool = False) -> None:
        """Make the configured user the author of rev, authored now."""
        await self._write("metaedit", "-r", rev, "--update-author", "--update-author-timestamp", wc=wc)

    async def abandon(self, revset: str, wc: bool = False) -> None:
        await self._write("abandon", revset, wc=wc)

    async def squash(self, frm: str, into: str, paths: Optional[list[str]] = None, keep_emptied: bool = False,
                     use_destination_message: bool = False, wc: bool = False) -> None:
        """Move the changes of frm (paths: only those files) into `into`."""
        args = ["--from", frm, "--into", into]
        if keep_emptied:
            args.append("--keep-emptied")
        if use_destination_message:
            args.append("--use-destination-message")
        await self._write("squash", *args, *fileset(paths), wc=wc)

    async def split(self, rev: str, paths: list[str], message: str, wc: bool = False) -> None:
        """Move the given files of rev into a new commit (described message) before it."""
        await self._write("split", "-r", rev, "-m", message, "--", *fileset(paths), wc=wc)

    async def restore(self, frm: str, into: str, paths: Optional[list[str]] = None, wc: bool = False) -> None:
        """Make the files (paths: only those) of `into` as they are in frm."""
        await self._write("restore", "--from", frm, "--into", into, *fileset(paths), wc=wc)

    async def rebase(self, revisions: Optional[str] = None, source: Optional[str] = None, branch: Optional[str] = None,
                     onto: Optional[str] = None, after: Optional[str] = None, wc: bool = False) -> None:
        """Move commits: revisions (just those), source (it and its descendants) or branch (the
        whole branch of it); onto a new parent, or inserted after a revision."""
        args = []
        for flag, value in (("-r", revisions), ("-s", source), ("-b", branch), ("-o", onto), ("-A", after)):
            if value is not None:
                args += [flag, value]
        await self._write("rebase", *args, wc=wc)

    async def duplicate(self, revs: list[str], onto: Optional[str] = None, after: Optional[str] = None,
                        before: Optional[str] = None, wc: bool = False) -> list[JJDuplicate]:
        """Copy commits (relations inside the set kept), onto / after / before a revision."""
        args = [a for r in revs for a in ("-r", r)]
        for flag, value in (("-o", onto), ("-A", after), ("--insert-before", before)):
            if value is not None:
                args += [flag, value]
        _, err = await self._write("duplicate", *args, wc=wc)
        return [JJDuplicate(m.group(1), m.group(2), m.group(3)) for m in _DUPLICATED_RE.finditer(err)]

    # -- bookmarks -----------------------------------------------------------------------------

    async def bookmarks(self, names: Optional[list[str]] = None, all_remotes: bool = False) -> list[str]:
        """Bookmark names (names: only those; all_remotes: remote ones too)."""
        args = ["--all-remotes"] if all_remotes else []
        out, _ = await self._jj("bookmark", "list", *args, "-T", 'name ++ "\\n"', *(["--", *names] if names else []))
        return [n.strip() for n in out.splitlines() if n.strip()]

    async def bookmark_targets(self) -> list[tuple[str, str, list[str]]]:
        """(name, remote ("" = local), commit ids) of every local and remote bookmark."""
        out, _ = await self._jj("bookmark", "list", "--all-remotes", "-T",
                                'name ++ "\\x1f" ++ if(remote, remote) ++ "\\x1f" ++ '
                                'added_targets.map(|c| c.commit_id()).join(" ") ++ "\\n"')
        rows = [line.split(FS) for line in out.splitlines()]
        return [(r[0], r[1], r[2].split()) for r in rows if len(r) == 3]

    async def conflicted_bookmarks(self) -> list[str]:
        """Local bookmarks that point at several commits (moved by two operations at once)."""
        out, _ = await self._jj("bookmark", "list", "--conflicted", "-T", 'if(!remote, name ++ "\\n")')
        return [n.strip() for n in out.splitlines() if n.strip()]

    async def bookmark_set(self, name: str, rev: str, wc: bool = False) -> None:
        """Point bookmark name at rev (created if needed, moved backwards if needed)."""
        await self._write("bookmark", "set", name, "-r", rev, "--allow-backwards", wc=wc)

    async def bookmark_create(self, name: str, rev: str, wc: bool = False) -> None:
        await self._write("bookmark", "create", name, "-r", rev, wc=wc)

    async def bookmark_delete(self, *names: str) -> None:
        await self._write("bookmark", "delete", *names)

    async def bookmark_track(self, name: str) -> None:
        """Track a remote bookmark (name@remote)."""
        await self._write("bookmark", "track", name)

    # -- workspaces ----------------------------------------------------------------------------

    async def workspaces(self) -> dict[str, tuple[str, str]]:
        """Workspace name -> (working-copy commit id, folder)."""
        out, _ = await self._jj("workspace", "list", "-T", 'name ++ "\\x1f" ++ target.commit_id() ++ "\\x1f" ++ root ++ "\\n"')
        result = {}
        for line in out.splitlines():
            f = line.split(FS)
            if len(f) == 3:
                result[f[0]] = (f[1], f[2])
        return result

    async def workspace_add(self, name: str, rev: str, folder: str, cwd: Optional[str] = None) -> None:
        """A new workspace `name` in folder, its working copy a new commit on rev."""
        await self._write("workspace", "add", "--name", name, "-r", rev, folder, wc=True, cwd=cwd)

    async def workspace_forget(self, name: str) -> None:
        await self._write("workspace", "forget", name)

    async def snapshot(self) -> None:
        """Record the folder's working copy (raises JJError, .stale, when another workspace
        rewrote it: see update_stale())."""
        await self._write("util", "snapshot", wc=True)

    async def update_stale(self) -> None:
        """Bring a working copy rewritten from another workspace up to date."""
        await self._write("workspace", "update-stale", wc=True)

    async def config_get(self, key: str) -> str:
        out, _ = await self._jj("config", "get", key)
        return out.strip()

    async def config_set(self, key: str, value: str) -> None:
        """Set a repository-level config value."""
        await self._write("config", "set", "--repo", key, value)

    async def git_clone(self, url: str, folder: str, env: Optional[dict[str, str]] = None) -> None:
        """Import a git repository into a new jj repository in folder (not colocated). No timeout:
        a big repository takes as long as it takes; its follower (clone_followers) can stop it."""
        def report(pid: int, phase: str, percent: Optional[int]) -> None:
            follower = clone_followers.get(url)
            if follower:
                follower(pid, phase, percent)
        await run(None, "git", "clone", "--no-colocate", url, folder, timeout=math.inf,
                  cwd=os.path.dirname(folder), env=env, config=self.config, progress=report)

    async def git_init(self, folder: str) -> None:
        """Make an empty jj repository in folder (not colocated)."""
        await run(None, "git", "init", "--no-colocate", folder, cwd=os.path.dirname(folder), config=self.config)

    async def git_remote_add(self, remote: str, url: str) -> None:
        await self._write("git", "remote", "add", remote, url)

    async def git_remote_remove(self, remote: str) -> None:
        """Forget a remote and its bookmarks (the local ones stay); resets the trunk() alias."""
        await self._write("git", "remote", "remove", remote)

    async def restore_remote_bookmarks(self, op: str) -> None:
        """Put the remote bookmarks (and which are tracked) back to those of an operation."""
        await self._write("op", "restore", "--what", "remote-tracking", op)

    async def git_fetch(self, remote: str, timeout: Optional[float] = None) -> None:
        await self._write("git", "fetch", "--remote", remote, timeout=timeout)

    async def git_push(self, remote: str, bookmark: str, timeout: Optional[float] = None) -> None:
        """Push one bookmark (from the workspace at path, its working copy recorded first)."""
        await self._write("git", "push", "--remote", remote, "--bookmark", bookmark, wc=True, timeout=timeout)

    async def _jj(self, *args: str, wc: bool = False, **kw) -> tuple[str, str]:
        pin = self.pin
        if pin is None:
            where = (self.folder or self.path) if wc else self.path
            return await run(where, *args, config=self.config, ignore_working_copy=not wc, **kw)
        # A trial's working-copy commands (new / edit moving a workspace's working copy) run in
        # its folder, so they act on that workspace; files are not touched (integrate() does).
        where = self.folder if wc and pin.off_log and self.folder and os.path.isdir(os.path.join(self.folder, ".jj")) else self.path
        out, err = await run(where, *args, config=self.config, ignore_working_copy=True,
                             at_op=pin.op, no_integrate=pin.off_log, **kw)
        if pin.off_log:
            pin.op = off_log_op(err) or pin.op
        return out, err

    async def _write(self, *args: str, **kw) -> tuple[str, str]:
        """A command that changes the repository (refused on a read-only pin)."""
        if self.pin is not None and not self.pin.off_log:
            raise ReadOnlyViewError(f"jj {' '.join(args[:2])}: refused, this view of the repository is read-only "
                                  f"(pinned at operation {self.pin.op[:12]})")
        return await self._jj(*args, **kw)
