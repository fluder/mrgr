"""
ACP agent registry (https://agentclientprotocol.com/get-started/registry).

The registry JSON is cached on disk so the backend list is available without
network; ``refresh`` re-fetches it when stale. Binary agents are downloaded,
checksum-verified and unpacked into the cache on first launch.
"""

import asyncio
import glob
import hashlib
import json
import re
import os
import platform
import shutil
import sys
import tarfile
import tempfile
import time
import zipfile
from dataclasses import dataclass, field

import httpx

import agent.settings as settings
from agent.log import claude as logger
from agent.shared.types import HarnessInfo

from . import mrgr_allow
from .env_vars import agent_meta, env_vars_for

_MAX_AGE = 3600.0  # seconds before the cached registry is re-fetched
_INSTALL_TIMEOUT = 600.0  # seconds for an npx/uvx package fetch


@dataclass(frozen=True)
class ExtraPackages:
    """npm packages an adapter needs besides its own, installed on its first use.

    ``env`` maps an env var to a bin name of the installed packages; the adapter gets the
    absolute path of that bin. Not part of the image: e.g. Claude Code may not be redistributed.
    """
    packages: tuple[str, ...]
    env: dict[str, str] = field(default_factory=dict)


# Registry id -> extra packages. Changing a pin installs into a new dir on next use; a package
# without an exact version (e.g. @latest) is reinstalled on its first use in each agent process.
EXTRA_PACKAGES: dict[str, ExtraPackages] = {
    "claude-acp": ExtraPackages(
        packages=("@anthropic-ai/claude-code@latest",),
        env={"CLAUDE_CODE_EXECUTABLE": "claude"},
    ),
}
_EXTRAS_MARKER = ".installed"


@dataclass(frozen=True)
class AcpAgentSpec:
    id: str
    name: str
    version: str
    description: str = ""
    distribution: dict = field(default_factory=dict)


_agents: dict[str, AcpAgentSpec] | None = None
_fetched_at = 0.0
_refresh_lock = asyncio.Lock()
_install_locks: dict[str, asyncio.Lock] = {}
_extras_refreshed: set[str] = set()  # adapter ids whose unpinned extras were reinstalled by this process
_warmed: set[tuple[str, str]] = set()  # (spec.id, package) pairs whose npx/uvx cache is confirmed warm

# Built-in scripted agent for UI tests (mock_agent.py); only when settings.MOCK_AGENT is on.
MOCK_HARNESS_ID = "acp-mock"


def _is_mock(harness_id: str) -> bool:
    return harness_id == MOCK_HARNESS_ID


def _mock_info() -> HarnessInfo | None:
    if not settings.MOCK_AGENT:
        return None
    return HarnessInfo(id=MOCK_HARNESS_ID, name="Mock (scripted)", version="1",
                       description="Plays back fixed scripts instead of a model, for UI tests. "
                                   "Prompt `script: <name>` or `script: {json}`.")


def _mock_command() -> list[str]:
    if not settings.MOCK_AGENT:
        raise RuntimeError(f"ACP agent {MOCK_HARNESS_ID!r} is not enabled here")
    return [sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock_agent.py")]


def _cache_root() -> str:
    return settings.ACP_CACHE_ROOT


def _registry_path() -> str:
    return os.path.join(_cache_root(), "registry.json")


def _platform_key() -> str:
    system = {"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}.get(platform.system(), "")
    arch = {"x86_64": "x86_64", "amd64": "x86_64", "aarch64": "aarch64", "arm64": "aarch64"}.get(platform.machine().lower(), "")
    return f"{system}-{arch}"


def _launcher(spec: AcpAgentSpec) -> tuple[str, dict] | None:
    """The distribution we can run here, preferring ones that need no download."""
    d = spec.distribution
    if "npx" in d and shutil.which("npx"):
        return "npx", d["npx"]
    if "uvx" in d and shutil.which("uvx"):
        return "uvx", d["uvx"]
    target = (d.get("binary") or {}).get(_platform_key())
    if target:
        return "binary", target
    return None


def _parse(data: dict) -> dict[str, AcpAgentSpec]:
    result = {}
    for a in data.get("agents", []):
        try:
            spec = AcpAgentSpec(id=a["id"], name=a["name"], version=a["version"],
                                description=a.get("description", ""), distribution=a["distribution"])
        except (KeyError, TypeError):
            continue
        if _launcher(spec):
            result[spec.id] = spec
    return result


def _load_cached() -> dict[str, AcpAgentSpec]:
    global _agents, _fetched_at
    if _agents is None:
        _agents = {}
        try:
            with open(_registry_path()) as f:
                _agents = _parse(json.load(f))
            _fetched_at = os.path.getmtime(_registry_path())
        except FileNotFoundError:
            pass
        except Exception:
            logger.warning("acp-registry: cached registry unreadable", exc_info=True)
    return _agents


def _info(spec: AcpAgentSpec) -> HarnessInfo:
    return HarnessInfo(
        id=f"acp-{spec.id}",
        name=spec.name,
        version=spec.version,
        description=spec.description,
        env_vars=env_vars_for(spec.id),
        **agent_meta(spec.id),
    )


def agents() -> dict[str, HarnessInfo]:
    """Agents runnable on this machine, from the last fetched registry; harness id -> entry, by name."""
    result = {i.id: i for i in (_info(s) for s in sorted(_load_cached().values(), key=lambda a: a.name.lower()))}
    mock = _mock_info()
    if mock:
        result[mock.id] = mock
    return result


def get(harness_id: str) -> HarnessInfo | None:
    """By harness id ("acp-<registry id>")."""
    if _is_mock(harness_id):
        return _mock_info()
    spec = _load_cached().get(harness_id.removeprefix("acp-"))
    return _info(spec) if spec else None


def _spec_for(harness_id: str) -> AcpAgentSpec:
    spec = _load_cached().get(harness_id.removeprefix("acp-"))
    if spec is None:
        raise RuntimeError(f"ACP agent {harness_id!r} is not in the registry (or can't run here)")
    return spec


async def refresh(force: bool = False) -> None:
    """Re-fetch the registry if stale; keeps the cached copy on failure."""
    global _agents, _fetched_at
    _load_cached()
    async with _refresh_lock:
        if not force and time.time() - _fetched_at < _MAX_AGE:
            return
        try:
            async with httpx.AsyncClient(follow_redirects=True) as client:
                resp = await client.get(settings.ACP_REGISTRY_URL, timeout=15)
                resp.raise_for_status()
                data = resp.json()
            parsed = _parse(data)
        except Exception as e:
            logger.warning("acp-registry: fetch from %s failed: %r", settings.ACP_REGISTRY_URL, e)
            _fetched_at = time.time()  # don't retry on every call while offline
            return
        os.makedirs(_cache_root(), exist_ok=True)
        tmp = _registry_path() + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.replace(tmp, _registry_path())
        _agents, _fetched_at = parsed, time.time()
        logger.info("acp-registry: %d runnable agents", len(parsed))


async def resolve_command(harness_id: str) -> tuple[list[str], dict[str, str]]:
    """Command line and extra env to launch the agent; installs binaries on first use."""
    if _is_mock(harness_id):
        return _mock_command(), {}
    spec = _spec_for(harness_id)
    executable, env = await resolve_executable(harness_id)
    _, d = _launcher(spec)
    return [*executable, *(d.get("args") or [])], env


async def resolve_executable(harness_id: str) -> tuple[list[str], dict[str, str]]:
    """Like resolve_command, without the launch args (e.g. `acp`): runs the agent's own CLI."""
    if _is_mock(harness_id):
        return _mock_command(), {}
    spec = _spec_for(harness_id)
    launcher = _launcher(spec)
    if launcher is None:
        raise RuntimeError(f"ACP agent {spec.id!r} has no distribution runnable on {_platform_key()}")
    kind, d = launcher
    env = dict(d.get("env") or {})
    extras = EXTRA_PACKAGES.get(spec.id)
    if extras:
        async with _install_locks.setdefault(spec.id, asyncio.Lock()):
            env.update(await asyncio.to_thread(_install_extras, spec.id, extras))
    if kind in ("npx", "uvx"):
        # Warm the package cache under the install lock so concurrent callers (startup probe
        # and an arriving member) never race the same npx/uvx download → ETXTBSY.
        warm_key = (spec.id, d["package"])
        async with _install_locks.setdefault(spec.id, asyncio.Lock()):
            if warm_key not in _warmed:
                await _warm_package(spec, kind, d)
                _warmed.add(warm_key)
        if kind == "npx":
            pkg_dir = _npx_package_dir(d["package"])
            pkg_ver = _npx_package_version(d["package"])
            bin_path = _find_npx_bin_versioned(pkg_dir, pkg_ver)
            if bin_path is None:
                raise RuntimeError(
                    f"ACP agent {spec.id!r}: warm verified but binary no longer found in npx cache"
                )
            # Return the absolute realpath so the jail runs the binary directly — never re-installs.
            # The path is under ~/.npm which fence engine adds to allowWrite → readable in the jail.
            return [bin_path], env
        return ["uvx", d["package"]], env
    async with _install_locks.setdefault(spec.id, asyncio.Lock()):
        cmd = await _install_binary(spec, d)
    return [cmd], env


async def install(harness_id: str) -> None:
    """Download the agent ahead of first launch: unpack binaries, warm the npx/uvx caches."""
    if _is_mock(harness_id):
        _mock_command()  # nothing to download; raises when not enabled
        return
    spec = _spec_for(harness_id)
    launcher = _launcher(spec)
    if launcher is None:
        raise RuntimeError(f"ACP agent {spec.id!r} has no distribution runnable on {_platform_key()}")
    kind, d = launcher
    extras = EXTRA_PACKAGES.get(spec.id)
    if extras:
        async with _install_locks.setdefault(spec.id, asyncio.Lock()):
            await asyncio.to_thread(_install_extras, spec.id, extras)
    if kind == "binary":
        async with _install_locks.setdefault(spec.id, asyncio.Lock()):
            await _install_binary(spec, d)
        return
    warm_key = (spec.id, d["package"])
    async with _install_locks.setdefault(spec.id, asyncio.Lock()):
        if warm_key not in _warmed:
            await _warm_package(spec, kind, d)
            _warmed.add(warm_key)


def _bin_names_from_dict(pkg: dict) -> list[str]:
    """Binary names from a parsed package.json dict (handles str or dict 'bin' field)."""
    b = pkg.get("bin")
    if isinstance(b, dict):
        return list(b.keys())
    pkg_name = pkg.get("name", "")
    return [pkg_name.rsplit("/", 1)[-1]] if pkg_name else []


def _npx_package_dir(package: str) -> str:
    """'@scope/name@ver' → '@scope/name', 'name@ver' → 'name' (node_modules subdir)."""
    if "/" in package:
        scope, rest = package.split("/", 1)
        return scope + "/" + rest.split("@")[0]
    return package.split("@")[0]


def _npx_package_version(package: str) -> str:
    """'@scope/name@ver' → 'ver', '@scope/name' → '', 'name@ver' → 'ver', 'name' → ''."""
    name = package.rsplit("/", 1)[-1]  # strip scope prefix
    parts = name.split("@", 1)
    return parts[1] if len(parts) > 1 else ""


def _npx_cache_root() -> str:
    return os.environ.get("npm_config_cache") or os.path.expanduser("~/.npm")


def _find_npx_bin_versioned(pkg_dir: str, version: str) -> str | None:
    """Return the realpath of a binary in a hash dir that matches the package version.

    Reads binary names from the package's own package.json 'bin' field, so it works for
    agents whose bin name differs from the package name (e.g. @google/gemini-cli -> gemini).
    Returns the resolved (non-symlink) path so callers can exec it without following symlinks.
    """
    base = os.path.join(_npx_cache_root(), "_npx")
    try:
        with os.scandir(base) as it:
            for entry in it:
                if not entry.is_dir():
                    continue
                pkg_json_path = os.path.join(entry.path, "node_modules", pkg_dir, "package.json")
                try:
                    with open(pkg_json_path) as f:
                        pkg = json.load(f)
                except (OSError, ValueError):
                    continue
                if version and pkg.get("version") != version:
                    continue
                bin_dir = os.path.join(entry.path, "node_modules", ".bin")
                for b in _bin_names_from_dict(pkg):
                    bp = os.path.join(bin_dir, b)
                    if os.path.lexists(bp):
                        try:
                            return os.path.realpath(bp)
                        except OSError:
                            return bp
    except OSError:
        pass
    return None


def _wipe_incomplete_npx_dirs(pkg_dir: str) -> int:
    """Remove _npx hash dirs that have the package but lack ALL .bin/ symlinks (failed Landlock installs)."""
    base = os.path.join(_npx_cache_root(), "_npx")
    removed = 0
    try:
        with os.scandir(base) as it:
            for entry in it:
                if not entry.is_dir():
                    continue
                pkg_json_path = os.path.join(entry.path, "node_modules", pkg_dir, "package.json")
                try:
                    with open(pkg_json_path) as f:
                        pkg = json.load(f)
                except (OSError, ValueError):
                    continue  # unreadable package.json — skip to avoid false wipe
                bin_names = _bin_names_from_dict(pkg)
                if not bin_names:
                    continue
                bin_dir = os.path.join(entry.path, "node_modules", ".bin")
                has_any_bin = any(os.path.lexists(os.path.join(bin_dir, b)) for b in bin_names)
                if not has_any_bin:
                    logger.info("acp-registry: wiping incomplete npx cache dir %s", entry.path)
                    shutil.rmtree(entry.path, ignore_errors=True)
                    removed += 1
    except OSError:
        pass
    return removed


async def _warm_package(spec: AcpAgentSpec, kind: str, d: dict) -> None:
    """Run a no-op via npx/uvx to populate the package cache; caller must hold the install lock."""
    if kind == "npx":
        cmd = ["npx", "-y", "-p", d["package"], "--", "node", "-e", ""]
        pkg_dir = _npx_package_dir(d["package"])
        pkg_ver = _npx_package_version(d["package"])
        # Wipe incomplete cache dirs BEFORE warming: jail-failed installs extract the package
        # but Landlock blocks .bin/ symlink creation, leaving a poisoned hash dir that npm
        # reuses on the next run (considers it cached) and never re-creates .bin/ from.
        n = _wipe_incomplete_npx_dirs(pkg_dir)
        if n:
            logger.info("acp-registry: wiped %d incomplete npx cache dir(s) for %s before warm", n, spec.id)
    else:
        cmd = ["uvx", "--from", d["package"], "python", "-c", ""]
    logger.info("acp-registry: warming %s %s via %s", spec.id, spec.version, kind)
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=_INSTALL_TIMEOUT)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise RuntimeError(f"ACP agent {spec.id!r}: {kind} install timed out")
    if proc.returncode != 0:
        tail = out.decode(errors="replace").strip()[-500:]
        raise RuntimeError(f"ACP agent {spec.id!r}: {kind} install failed: {tail}")
    if kind != "npx":
        return
    # Verify a binary exists for this exact version — npx exits 0 even when Landlock blocked
    # .bin/ creation inside a jail, and even when it reused a stale cache dir.
    if not _find_npx_bin_versioned(pkg_dir, pkg_ver):
        tail = out.decode(errors="replace").strip()[-500:]
        raise RuntimeError(
            f"ACP agent {spec.id!r}: warm succeeded but no binary (v{pkg_ver or 'latest'}) "
            f"found in any npx cache dir; output: {tail}"
        )


def _extras_dir(agent_id: str, packages: tuple[str, ...]) -> str:
    key = hashlib.sha256("\n".join(sorted(packages)).encode()).hexdigest()[:16]
    return os.path.join(_cache_root(), "npm", agent_id, key)


def _extras_env(dest: str, extras: ExtraPackages) -> dict[str, str]:
    env = {}
    for var, bin_name in extras.env.items():
        path = os.path.join(dest, "node_modules", ".bin", bin_name)
        if not os.path.lexists(path):
            raise RuntimeError(f"extra npm packages in {dest}: no {bin_name!r} bin")
        env[var] = os.path.realpath(path)
    return env


def _is_pinned(package: str) -> bool:
    """True if the npm spec names an exact version (``name@1.2.3``), not a tag or range."""
    version = package.rpartition("@")[2] if package.rfind("@") > 0 else ""
    return bool(re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?", version))


def _install_extras(agent_id: str, extras: ExtraPackages) -> dict[str, str]:
    """Install the adapter's extra npm packages once (blocking); returns the env pointing at them.

    Lives in the ACP cache: shared by all agent homes, read-only inside jails. A file lock keeps
    two backends on the same cache from installing at once; the install goes to a temp dir and
    is renamed into place, so a half install is never used. Caller holds the adapter's lock.
    """
    import fcntl
    import subprocess

    dest = _extras_dir(agent_id, extras.packages)
    marker = os.path.join(dest, _EXTRAS_MARKER)
    wanted = "\n".join(sorted(extras.packages)) + "\n"
    parent = os.path.dirname(dest)
    os.makedirs(parent, exist_ok=True)
    with open(os.path.join(parent, ".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(marker) as f:
                installed = f.read() == wanted
        except OSError:
            installed = False
        pinned = all(_is_pinned(p) for p in extras.packages)
        if installed and (pinned or agent_id in _extras_refreshed):
            return _extras_env(dest, extras)
        try:
            env = _install_extras_now(agent_id, extras, dest, wanted, parent)
        except RuntimeError:
            if not installed:
                raise
            logger.warning("acp-registry: refreshing extra npm packages for %s failed, keeping the "
                           "installed ones", agent_id, exc_info=True)
            env = _extras_env(dest, extras)
        _extras_refreshed.add(agent_id)
        return env


def _install_extras_now(agent_id: str, extras: ExtraPackages, dest: str, wanted: str,
                        parent: str) -> dict[str, str]:
    """Install into a temp dir and rename it over ``dest``; caller holds the file lock."""
    import subprocess

    spec_text = " ".join(extras.packages)
    logger.info("acp-registry: installing extra npm packages for %s: %s", agent_id, spec_text)
    tmp = tempfile.mkdtemp(dir=parent, prefix=".tmp-")
    try:
        os.chmod(tmp, 0o755)  # mkdtemp's 0700 would hide it from other users
        try:
            proc = subprocess.run(
                ["npm", "install", "--prefix", tmp, "--no-save", "--no-audit", "--no-fund",
                 "--no-package-lock", *extras.packages],
                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=_INSTALL_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(f"ACP agent {agent_id!r}: installing {spec_text} timed out")
        except OSError as e:
            raise RuntimeError(f"ACP agent {agent_id!r}: installing {spec_text} failed: {e}")
        if proc.returncode != 0:
            tail = proc.stdout.decode(errors="replace").strip()[-500:]
            raise RuntimeError(f"ACP agent {agent_id!r}: installing {spec_text} failed: {tail}")
        _extras_env(tmp, extras)  # every wanted bin is there
        with open(os.path.join(tmp, _EXTRAS_MARKER), "w") as f:
            f.write(wanted)
        shutil.rmtree(dest, ignore_errors=True)  # an unmarked leftover
        os.rename(tmp, dest)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # Older pins of this adapter: only a previous build used them (pins change with a new
    # build, whose start ends the old adapter processes), so nothing running needs them.
    for entry in os.scandir(parent):
        if entry.is_dir(follow_symlinks=False) and entry.path != dest:
            shutil.rmtree(entry.path, ignore_errors=True)
    logger.info("acp-registry: installed extra npm packages for %s into %s", agent_id, dest)
    return _extras_env(dest, extras)


async def _install_binary(spec: AcpAgentSpec, target: dict) -> str:
    dest = os.path.join(_cache_root(), "bin", spec.id, spec.version)
    cmd = os.path.normpath(os.path.join(dest, target["cmd"]))
    if not cmd.startswith(dest + os.sep):
        raise RuntimeError(f"ACP agent {spec.id!r}: cmd escapes install dir")
    if os.path.isfile(cmd):
        return cmd
    logger.info("acp-registry: installing %s %s from %s", spec.id, spec.version, target["archive"])
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(dest)) as tmp:
        archive = os.path.join(tmp, "download")
        digest = hashlib.sha256()
        async with httpx.AsyncClient(follow_redirects=True) as client:
            async with client.stream("GET", target["archive"], timeout=httpx.Timeout(30, read=300)) as resp:
                resp.raise_for_status()
                with open(archive, "wb") as f:
                    async for chunk in resp.aiter_bytes():
                        digest.update(chunk)
                        f.write(chunk)
        expected = target.get("sha256")
        if expected and digest.hexdigest() != expected.lower():
            raise RuntimeError(f"ACP agent {spec.id!r}: checksum mismatch for {target['archive']}")
        staging = os.path.join(tmp, "out")
        await asyncio.to_thread(_unpack, archive, staging, os.path.relpath(cmd, dest))
        os.replace(staging, dest)
    os.chmod(cmd, os.stat(cmd).st_mode | 0o111)
    return cmd


def _unpack(archive: str, dest: str, cmd_rel: str) -> None:
    os.makedirs(dest)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as z:
            for name in z.namelist():
                _check_inside(dest, name)
            z.extractall(dest)
    elif tarfile.is_tarfile(archive):
        with tarfile.open(archive) as t:
            members = []
            for m in t.getmembers():
                _check_inside(dest, m.name)
                if m.issym() or m.islnk():
                    _check_inside(dest, os.path.join(os.path.dirname(m.name), m.linkname) if m.issym() else m.linkname)
                elif not (m.isfile() or m.isdir()):
                    continue  # devices, fifos
                members.append(m)
            t.extractall(dest, members=members)
    else:
        # Some agents publish the executable itself rather than an archive.
        path = os.path.join(dest, cmd_rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        shutil.move(archive, path)


def _check_inside(root: str, name: str) -> None:
    path = os.path.normpath(os.path.join(root, name))
    if os.path.isabs(name) or not (path == root or path.startswith(root + os.sep)):
        raise RuntimeError(f"archive entry escapes install dir: {name!r}")


def allow_mrgr(harness_id: str, env: dict[str, str]) -> None:
    """Pre-allow the mrgr CLI in the harness's own config, for harnesses that decide permissions
    themselves instead of asking the ACP client (see mrgr_allow). `env` is the launch env (HOME…)."""
    mrgr_allow.allow_in_config(harness_id.removeprefix("acp-"), env)
