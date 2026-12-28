"""Import/export engines for jj-managed repositories.

The managed repository is always a jj repo; an exchange moves history across its
boundary. GitExchange talks to any git remote (URL or local repository path) through
jj's own git integration, so the result can be pulled from / pushed to plain git.
"""
from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
import signal
from typing import TYPE_CHECKING, Optional
from urllib.parse import unquote, urlsplit

import agent.settings as settings
from agent.log import git as logger
from agent.shared.interfaces.managed_repository_engine import IRepositoryExchange
from agent.shared.types.repository import RemoteCheckError
from common import mask_url_credentials

from ..empty_project import is_empty_project_url
from .base import _OWN_PREFIXES
from .cli import JJError, JJManager, bookmark

if TYPE_CHECKING:
    from .repository import JJManagedRepositoryDescriptor


def ssh_command(key_path: str) -> str:
    # IdentitiesOnly=yes stops ssh from also offering the agent's default keys.
    return f"ssh -i {shlex.quote(key_path)} -o IdentitiesOnly=yes"


# Stands for the address of a clone in its error text until the sentence around it is mended.
_ADDRESS = "\0"


def _without_address(line: str, url: str) -> str:
    """line of a failed clone's output without the address, as typed or as git prints it."""
    host, path = re.match(r"(?:[\w+.-]+://)?(?:[^/]*@)?(\[[^\]]*\]|[^/:?#]*)(?::\d+)?[:/]*([^?#]*)", url).groups()
    path = path.strip("/").removesuffix(".git")
    end = r"(?=[:.,)]*(?:\s|$))"

    def bare(m: re.Match) -> str:
        # Not in quotes: the address, or a link of the server's message (kept without login and query).
        if host in m[0] and path in m[0]:
            return _ADDRESS
        return re.sub(r"\?.*", "", re.sub(r"://\S*@", "://", m[0]))

    line = re.sub(rf"['\"]?{re.escape(url)}/?['\"]?{end}", _ADDRESS, line)
    line = re.sub(rf"['\"][\w+.-]+://\S*?{end}", _ADDRESS, line)
    line = re.sub(rf"[\w+.-]+://\S*?{end}", bare, line)
    if host:
        line = re.sub(rf"[^\s'\"]+@{re.escape(host)}{end}", _ADDRESS, line)
        line = re.sub(rf"(resolve host(?:name)?):? {re.escape(host)}{end}", r"\1", line)
    if path:
        for name in {path, unquote(path)}:
            start = r"(?:['\"]/?|/|)" if "/" in name else r"(?:['\"]/?|/)"  # one bare word may be any word
            line = re.sub(rf"(?<!\S){start}{re.escape(name)}(?:\.git)?/?['\"]?{end}", _ADDRESS, line)
    line = re.sub(rf"^(?:unable to access )?{_ADDRESS}:\s*", "", line)
    line = re.sub(rf"(repository) {_ADDRESS}", r"\1", line)
    line = re.sub(rf"(?:\s(?:for|at|to|from|of|in)|:)? {_ADDRESS}(?=[:.]|$)", "", line)
    return "" if line == _ADDRESS else line.replace(_ADDRESS, "the address")


def _clone_error(stderr: str, url: str) -> str:
    """Why a clone of url failed, in whole sentences: its output without the address (it may hold
    a login or a token), jj's identity warnings and hints, progress lines and ssh's known-hosts notes."""
    noise = ("Warning:", "warning:", "Hint:", "Until configured", "pushed to remotes", "Fetching into", "jj config set")
    progress = r"(?:remote:\s*)?(?:Enumerating|Counting|Compressing|Receiving|Resolving|Total)\b.*\d.*"
    prefixes = r"^(?:(?:git|ssh|error|fatal|remote|remote error|git process failed|external git program failed):\s*)+"
    sentences: list[str] = []
    for line in stderr.splitlines():
        line = re.sub(r"^(?:git:\s*)+", "", line.strip())
        if line.startswith(noise) or re.fullmatch(progress, line) or "to the list of known hosts" in line:
            continue
        reason = _without_address(re.sub(prefixes, "", line, flags=re.IGNORECASE), url).strip()
        if not re.search(r"[^\W\d_]", reason):  # empty, or a line drawn by the server
            continue
        if reason == line and reason[0].islower() and sentences and sentences[-1][-1] not in ".!?":
            sentences[-1] += f" {reason}"  # the line before goes on
        else:
            sentences.append(reason[0].upper() + reason[1:])
    sentences = [s if s[-1] in ".!?" else s.rstrip(":, ") + "." for s in sentences]
    return " ".join(dict.fromkeys(sentences)) or "Git gave no reason."


def display_address(url: str) -> str:
    """url without what may be secret: the login and the query of a URL are shown as ***."""
    if "://" not in url:
        return url
    base, query, _ = url.partition("?")
    return mask_url_credentials(base) + ("?***" if query else "")


def _host(url: str) -> str:
    if "://" in url:
        host = urlsplit(url).hostname
    else:
        m = re.match(r"^[^@/\s]+@([^:/\s]+):", url)
        host = m.group(1) if m else None
    return host or "this machine"


# What git and ssh say (LC_ALL=C); the exit code is 128 for all of them.
_CHECK_ERRORS = (
    ("key", ("permission denied (", "too many authentication failures")),
    ("unreachable", ("could not resolve host", "connection refused", "failed to connect", "couldn't connect",
                     "no route to host", "network is unreachable", "connection timed out", "operation timed out",
                     "connection reset")),
    ("not_found", ("repository not found", "could not find repository", "' not found", "could not be found", "does not exist",
                   "does not appear to be a git repository", "authentication failed", "could not read username",
                   "could not read password", "access denied", "returned error: 401", "returned error: 403")),
)


def _check_error(url: str, ssh_key_path: Optional[str], reason: str, stderr: str = "") -> RemoteCheckError:
    if stderr:
        text = stderr.lower().replace("permission denied (os error", "")  # a file here, not the server
        reason = next((r for r, signs in _CHECK_ERRORS if any(s in text for s in signs)), reason)
    host = _host(url)
    if reason == "key" and ssh_key_path and 'load key "' in stderr.lower():  # ssh could not load it, so it never sent it
        message = f"The key “{os.path.basename(ssh_key_path)}” can not be read. Add it again with its whole text."
    elif reason == "key" and ssh_key_path:
        message = (f"The server refused the key “{os.path.basename(ssh_key_path)}”. Choose another key, "
                   "or add its public key on the server.")
    elif reason == "other":
        text = _clone_error(stderr, url)
        text = re.sub(r"\?[^\s'\"]+", "?***", mask_url_credentials(text))
        message = f"The repository could not be checked: {text.rstrip('.')}."
    else:
        message = {
            "key": "The server refused the connection without a key. Choose a key.",
            "unreachable": f"Could not reach {host}. Check the address.",
            "not_found": f"The repository was not found on {host}, or there is no access to it. "
                         "Check the address and the key.",
            "foreign": "This repository has a different history than the project. Use an empty one, "
                       "or one with the same history.",
            "has_commits": "This repository already has commits. Clone it as a new project instead.",
            "timeout": f"{host} did not answer in time. Try again.",
            "too_long": "Checking this repository took too long.",
        }[reason]
    return RemoteCheckError(reason=reason, message=message)


def _kill_group(proc: asyncio.subprocess.Process) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


async def _check_git(*args: str, ssh_key_path: Optional[str] = None) -> tuple[int, str, str]:
    """(exit code, stdout, stderr) of a git command of the check. Not logged or traced: its arguments
    and output can hold a login. Cancelled (a time limit), it ends git and the ssh below it."""
    ssh = ssh_command(ssh_key_path) if ssh_key_path else "ssh"
    env = {**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0", "GIT_NO_LAZY_FETCH": "1",
           "GIT_SSH_COMMAND": f"{ssh} -o BatchMode=yes"}
    env["PATH"] = "/usr/local/bin:" + env.get("PATH", "/usr/bin:/bin")
    spawn = asyncio.ensure_future(asyncio.create_subprocess_exec(
        "git", *args, env=env, start_new_session=True,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL))
    try:
        proc = await asyncio.shield(spawn)
        out, err = await proc.communicate()
    except asyncio.CancelledError:
        proc = await spawn
        _kill_group(proc)
        await proc.wait()
        raise
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


class GitExchange(IRepositoryExchange):
    kind = "git"

    def accepts(self, url: str) -> bool:
        # Any URL git understands, or a local directory holding a git repository.
        if os.path.isdir(url):
            return os.path.exists(os.path.join(url, ".git")) or os.path.exists(os.path.join(url, "HEAD"))
        return bool(re.match(r"^(https?|ssh|git|file)://", url) or re.match(r"^[^@/\s]+@[^:/\s]+:", url))

    async def clone(self, url: str, root: str, ssh_key_path: Optional[str] = None) -> None:
        os.makedirs(os.path.dirname(root), exist_ok=True)
        env = {"GIT_SSH_COMMAND": ssh_command(ssh_key_path)} if ssh_key_path else None
        try:
            await JJManager(None).git_clone(url, root, env=env)
        except JJError as e:
            error = _check_error(url, ssh_key_path, "other", e.stderr)
            raise RuntimeError(_clone_error(e.stderr, url) if error.reason == "other" else error.message) from None

    async def fetch(self, repo: "JJManagedRepositoryDescriptor", remote: str = "origin") -> None:
        try:
            await repo.jj.git_fetch(remote, timeout=settings.CLONE_TIMEOUT)
        except JJError as e:
            raise JJError(e.cmd, e.code, mask_url_credentials(e.stderr)) from None

    async def push(self, repo: "JJManagedRepositoryDescriptor", workspace_path: str, branch: str, remote: str = "origin") -> None:
        try:
            await JJManager(workspace_path).git_push(remote, branch, timeout=settings.CLONE_TIMEOUT)
        except JJError as e:
            raise RuntimeError(mask_url_credentials(e.stderr.strip())) from None

    async def default_branch(self, repo: "JJManagedRepositoryDescriptor") -> str:
        # jj records the remote's HEAD as the trunk() alias on clone.
        try:
            trunk = await repo.jj.config_get('revset-aliases."trunk()"')
            # Only a plain "name@remote" alias is the remote's HEAD; anything else (e.g. after
            # cloning an empty remote) is jj's built-in default revset, not a branch name.
            m = re.fullmatch(r'(?:present\()?"?([^\s()|@"]+)"?@"?[^\s()|@"]+"?\)?', trunk)
            if m:
                return m.group(1)
        except JJError:
            pass
        try:
            out = await repo._git("symbolic-ref", "refs/remotes/origin/HEAD")
            return out.strip().split("/")[-1]
        except RuntimeError:
            pass
        for candidate in ("main", "master"):
            if await repo.jj.exists(f"present({bookmark(candidate)})"):
                return candidate
        logger.warning("jj: could not determine default branch of %s", repo.root)
        return "main"

    async def check(self, repo: "JJManagedRepositoryDescriptor", url: str, ssh_key_path: Optional[str],
                    history: bool = True) -> Optional[str]:
        if not GitExchange.accepts(self, url):
            raise ValueError("This is not a repository address.")
        try:
            async with asyncio.timeout(settings.REMOTE_ANSWER_TIMEOUT):
                code, out, err = await _check_git("ls-remote", "--symref", "--", url, ssh_key_path=ssh_key_path)
        except TimeoutError:
            raise _check_error(url, ssh_key_path, "timeout") from None
        if code:
            raise _check_error(url, ssh_key_path, "other", err or f"git ended with {code}")
        head = re.search(r"^ref: refs/heads/(\S+)\tHEAD$", out, re.M)
        branches = re.findall(r"\trefs/heads/(\S+)$", out, re.M)
        if history and (branches or "\trefs/tags/" in out):
            try:
                async with asyncio.timeout(settings.CLONE_TIMEOUT):
                    await self._check_history(repo, url, ssh_key_path, branches)
            except TimeoutError:
                raise _check_error(url, ssh_key_path, "too_long") from None
        return head.group(1) if head else None

    async def _check_history(self, repo: "JJManagedRepositoryDescriptor", url: str, ssh_key_path: Optional[str],
                             branches: list[str]) -> None:
        """Refuses a remote of another history: each branch both sides have must share it (a pull
        moves local work onto it); without such a branch, any branch or tag."""
        ours: dict[str, list[str]] = {}
        for name, remote, ids in await repo.jj.bookmark_targets():
            if remote in ("", "origin") and not name.startswith(_OWN_PREFIXES):
                ours.setdefault(name, []).extend(i for i in ids if i.strip("0"))  # not the root commit
        ours = {name: ids for name, ids in ours.items() if ids}
        if not ours:
            raise _check_error(url, ssh_key_path, "has_commits")

        # The commits are fetched into a folder of their own that only borrows the repository's
        # objects. One left by a killed agent is dropped by the next check.
        folder = repo.root.rstrip(os.sep) + ".checking"

        async def git(*args: str, ok: tuple[int, ...] = (0,)) -> tuple[int, str]:
            code, out, err = await _check_git(f"--git-dir={folder}", *args, ssh_key_path=ssh_key_path)
            if code not in ok:
                raise _check_error(url, ssh_key_path, "other", err or f"git ended with {code}")
            return code, out

        async def shared(one: str, others: list[str]) -> bool:
            return (await git("merge-base", one, *others, ok=(0, 1)))[0] == 0

        await asyncio.to_thread(shutil.rmtree, folder, True)
        try:
            await git("init", "-q", "--bare", folder)
            with open(os.path.join(folder, "objects", "info", "alternates"), "w") as f:
                f.write(os.path.join(os.path.abspath(repo._git_dir()), "objects") + "\n")
            # As a named remote: git refuses a filtered fetch from a bare path.
            await git("-c", f"remote.new.url={url}", "fetch", "-q", "--no-tags", "--no-write-fetch-head", "--filter=tree:0", "new",
                      "+refs/heads/*:refs/heads/*", "+refs/tags/*:refs/tags/*")
            common = [name for name in branches if name in ours]
            if common:
                ok = all([await shared(f"refs/heads/{name}", ours[name]) for name in common])
            else:
                _, out = await git("for-each-ref", "--format=%(objecttype) %(*objecttype) %(objectname)")
                tips = list({line.split()[-1] for line in out.splitlines() if "commit" in line.split()[:-1]})
                ok = any([await shared(i, tips) for i in {i for ids in ours.values() for i in ids}]) if tips else False
            if not ok:
                raise _check_error(url, ssh_key_path, "foreign")
        finally:
            await asyncio.shield(asyncio.to_thread(shutil.rmtree, folder, True))


class EmptyExchange(GitExchange):
    """A project started without an external repository: nothing to clone. Once it has a git
    remote, fetch and push are those of git."""

    def accepts(self, url: str) -> bool:
        return is_empty_project_url(url)

    async def clone(self, url: str, root: str, ssh_key_path: Optional[str] = None) -> None:
        try:
            os.makedirs(os.path.dirname(root), exist_ok=True)
            await JJManager(None).git_init(root)
        except (JJError, OSError) as e:
            reason = _clone_error(e.stderr, url) if isinstance(e, JJError) else e.strerror or str(e)
            raise RuntimeError(f"The project could not be created: {reason.rstrip('.')}.") from None
