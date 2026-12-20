#!/usr/bin/env python3
"""
Generate agent/infra/engines/lsp/lspconfig_commands.json: the command that starts each language server, taken
from the server configs (lsp/<name>.lua) of nvim-lspconfig (https://github.com/neovim/nvim-lspconfig).

mason-registry tells how to install a server and names its executables, but not the arguments it needs to talk
LSP over stdio (``--stdio``, ``lsp``, ``server``, ...). nvim-lspconfig has them as ``cmd`` in each config; its
mason entry links to the config by name (``neovim.lspconfig``).

Run by hand (not at runtime, not in the image build), then review and commit the diff of the generated file:

    python3 agent/scripts/lspconfig_commands.py              # latest nvim-lspconfig release
    python3 agent/scripts/lspconfig_commands.py --ref v2.13.0

Python standard library only, no Lua interpreter: the configs are read as text. Taken are
  * ``cmd = { 'bin', 'arg', ... }``: a list of plain string literals;
  * ``cmd = function(dispatchers, config) ... vim.lsp.rpc.start({ cmd, 'arg', ... }, dispatchers) end`` in exactly
    the two shapes nvim-lspconfig uses for a fixed command (see _RPC_LOCAL_BIN / _RPC_LITERAL).
Everything else (other functions, values computed in Lua, variables, aliases of other configs, configs without
``cmd``) is skipped, never guessed, and listed in the output so that it can be added to the hand-written table
in mason_registry.py if needed. With the mason registry (default: its latest release) the output also lists the
linked packages that cannot use the generated command.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tarfile
import urllib.request
import zipfile

REPOSITORY = "https://github.com/neovim/nvim-lspconfig"
_TARBALL = "https://codeload.github.com/neovim/nvim-lspconfig/tar.gz/refs/tags/{ref}"
_LATEST = REPOSITORY + "/releases/latest"
_REGISTRY = "https://github.com/mason-org/mason-registry/releases/latest/download/registry.json.zip"
_OUTPUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "agent", "infra", "engines", "lsp",
                       "lspconfig_commands.json")


def _get(url: str) -> tuple[bytes, str]:
    req = urllib.request.Request(url, headers={"User-Agent": "lspconfig-commands-generator"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return resp.read(), resp.geturl()


def latest_tag() -> str:
    """Tag of the latest release (the releases/latest page redirects to .../releases/tag/<tag>)."""
    _, url = _get(_LATEST)
    m = re.search(r"/releases/tag/([^/?#]+)$", url)
    if not m:
        raise SystemExit(f"cannot tell the latest release from {url}")
    return m.group(1)


def fetch_configs(ref: str) -> tuple[str, dict[str, str]]:
    """(commit, {config name: lua source}) of lsp/*.lua at tag *ref*. Read from the archive in memory."""
    data, _ = _get(_TARBALL.format(ref=ref))
    configs: dict[str, str] = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        commit = tar.pax_headers.get("comment", "").strip()  # git archive records the commit here
        for member in tar.getmembers():
            parts = member.name.split("/")
            if member.isfile() and len(parts) == 3 and parts[1] == "lsp" and parts[2].endswith(".lua"):
                f = tar.extractfile(member)
                if f is not None:
                    configs[parts[2][:-4]] = f.read().decode("utf-8")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise SystemExit(f"the archive of {ref} does not name its commit")
    if not configs:
        raise SystemExit(f"no lsp/*.lua in {ref}")
    return commit, configs


# ---- reading Lua as text --------------------------------------------------------------------------------

_LONG_OPEN = re.compile(r"\[(=*)\[")


def _skip_string(s: str, i: int) -> int:
    """Index after the string literal that starts at s[i] (quote or long bracket), or -1 if none starts there."""
    if s[i] in "'\"":
        q, j = s[i], i + 1
        while j < len(s) and s[j] != q:
            if s[j] == "\n":
                return -1
            j += 2 if s[j] == "\\" else 1
        return j + 1 if j < len(s) else -1
    m = _LONG_OPEN.match(s, i)
    if m:
        end = s.find("]" + m.group(1) + "]", m.end())
        return -1 if end < 0 else end + len(m.group(1)) + 2
    return -1


def strip_comments(s: str) -> str:
    out: list[str] = []
    i = 0
    while i < len(s):
        if s.startswith("--", i):
            m = _LONG_OPEN.match(s, i + 2)
            if m:
                end = s.find("]" + m.group(1) + "]", m.end())
                i = len(s) if end < 0 else end + len(m.group(1)) + 2
            else:
                end = s.find("\n", i)
                i = len(s) if end < 0 else end
            continue
        if s[i] in "'\"[":
            j = _skip_string(s, i)
            if j > 0:
                out.append(s[i:j])
                i = j
                continue
        out.append(s[i])
        i += 1
    return "".join(out)


def _top_level(s: str, start: int):
    """Yields (index, char) of s from *start* at bracket depth 0, strings skipped; stops at an unmatched closer."""
    depth, i = 0, start
    while i < len(s):
        c = s[i]
        if c in "'\"" or (c == "[" and _LONG_OPEN.match(s, i)):
            j = _skip_string(s, i)
            if j < 0:
                return
            i = j
            continue
        if c in "{([":
            depth += 1
        elif c in "})]":
            if depth == 0:
                yield i, c
                return
            depth -= 1
        elif depth == 0:
            yield i, c
        i += 1


def _closing(s: str, open_at: int) -> int:
    """Index of the bracket closing the one at s[open_at], or -1."""
    last = -1
    for i, c in _top_level(s, open_at + 1):
        last = i if c in "})]" else -1
    return last


def _field_value(table: str, name: str) -> str | None:
    """Source text of the value of field *name* at depth 0 of a table body, or None."""
    starts = [i for i, c in _top_level(table, 0)]
    for i in starts:
        if table.startswith(name, i) and (i == 0 or not (table[i - 1].isalnum() or table[i - 1] in "_.")):
            m = re.compile(r"\s*=\s*(?!=)").match(table, i + len(name))
            if not m:
                continue
            j = m.end()
            end = len(table)
            for k, c in _top_level(table, j):
                if c in ",;":
                    end = k
                    break
            return table[j:end].strip()
    return None


_STR = r"'[^'\\\n]*'|\"[^\"\\\n]*\""
_LIST = re.compile(rf"\{{\s*((?:{_STR})(?:\s*,\s*(?:{_STR}))*)?\s*,?\s*\}}")


def plain_list(text: str) -> list[str] | None:
    """['a', 'b'] for the Lua text ``{ 'a', "b" }`` (string literals only, no escapes), else None."""
    m = _LIST.fullmatch(text)
    if not m:
        return None
    return [t[1:-1] for t in re.findall(_STR, m.group(1) or "")]


def _ws(text: str) -> str:
    return " ".join(text.split())


_ARGS = rf"((?:\s*,\s*(?:{_STR}))*)"
# A fixed executable, preferring the project's own node_modules/.bin copy of it.
_RPC_LOCAL_BIN = re.compile(
    rf"function\(dispatchers, config\) local cmd = ({_STR}) "
    r"if \(config or \{\}\)\.root_dir then "
    r"local local_cmd = vim\.fs\.joinpath\(config\.root_dir, 'node_modules/\.bin', cmd\) "
    r"if vim\.fn\.executable\(local_cmd\) == 1 then cmd = local_cmd end end "
    rf"return vim\.lsp\.rpc\.start\(\{{ cmd{_ARGS} \}}, dispatchers\) end"
)
# A fixed command written out.
_RPC_LITERAL = re.compile(
    rf"function\(dispatchers(?:, config)?\) return vim\.lsp\.rpc\.start\(\{{ ({_STR}){_ARGS} \}}, dispatchers\) end"
)
_ALIAS = re.compile(r"^return\s+vim\.tbl_extend\(\s*'force'\s*,\s*vim\.lsp\.config\.(\w+)\s*,", re.M)


def rpc_start(text: str) -> list[str] | None:
    """The command of a ``cmd = function ...`` in one of the two known fixed shapes, else None."""
    norm = _ws(text)
    m = _RPC_LOCAL_BIN.fullmatch(norm) or _RPC_LITERAL.fullmatch(norm)
    if not m:
        return None
    return [m.group(1)[1:-1]] + [t[1:-1] for t in re.findall(_STR, m.group(2))]


def extract(name: str, source: str) -> tuple[str, list[str] | str | None]:
    """(kind, value): ("list" | "rpc_start", argv), ("alias", target name), or a skip kind with the cmd text."""
    s = strip_comments(source)
    alias = _ALIAS.search(s)
    if alias:
        return "alias", alias.group(1)
    m = re.search(r"^return\s*\{", s, re.M)
    if not m:
        return "no_table", None
    end = _closing(s, m.end() - 1)
    if end < 0:
        return "no_table", None
    value = _field_value(s[m.end():end], "cmd")
    if value is None:
        return "no_cmd", None
    if value.startswith("{"):
        argv = plain_list(value)
        if argv:
            return "list", argv
        return ("empty_list", value) if argv == [] else ("computed_table", value)
    if value.startswith("function"):
        argv = rpc_start(value)
        return ("rpc_start", argv) if argv else ("function", None)
    return "other", value


# ---- report against the mason registry --------------------------------------------------------------------

def fetch_registry(url: str) -> list[dict]:
    data, _ = _get(url)
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            data = z.read("registry.json")
    return json.loads(data)


def registry_report(registry: list[dict], commands: dict[str, list[str]], kinds: dict[str, str]) -> list[str]:
    lsp = [p for p in registry if isinstance(p, dict) and "LSP" in (p.get("categories") or [])]
    linked = [p for p in lsp if (p.get("neovim") or {}).get("lspconfig")]
    missing, skipped, foreign, usable = [], [], [], 0
    for p in sorted(linked, key=lambda p: p["name"]):
        ln = p["neovim"]["lspconfig"]
        if ln not in kinds:
            missing.append(f"{p['name']} -> {ln}")
        elif ln not in commands:
            skipped.append(f"{p['name']} -> {ln} ({kinds[ln]})")
        elif os.path.basename(commands[ln][0]) not in (p.get("bin") or {}):
            foreign.append(f"{p['name']} -> {ln}: {' '.join(commands[ln])}  (package bins: "
                           f"{', '.join(sorted(p.get('bin') or {})) or 'none'})")
        else:
            usable += 1
    out = [f"mason registry: {len(lsp)} LSP packages, {len(linked)} linked to an lspconfig name, "
           f"{usable} can use the generated command"]
    out += _group("linked to a name that is not in lsp/", missing)
    out += _group("linked to a config that was skipped", skipped)
    out += _group("cmd[0] is not an executable of the package", foreign)
    return out


def _group(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    return ["", f"{title} ({len(items)}):"] + [f"  {i}" for i in items]


# ---- main -------------------------------------------------------------------------------------------------

def write_json(path: str, ref: str, commit: str, commands: dict[str, list[str]]) -> None:
    head = {
        "$comment": "Generated by agent/scripts/lspconfig_commands.py from the lsp/*.lua configs of "
                    "nvim-lspconfig: language server config name -> command. Do not edit by hand.",
        "source": {"repository": REPOSITORY, "tag": ref, "commit": commit},
    }
    lines = ["{"]
    for k, v in head.items():
        lines.append(f"  {json.dumps(k)}: {json.dumps(v)},")
    lines.append('  "commands": {')
    items = sorted(commands.items())
    for n, (k, v) in enumerate(items):
        lines.append(f"    {json.dumps(k)}: {json.dumps(v)}" + ("," if n < len(items) - 1 else ""))
    lines += ["  }", "}", ""]
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write("\n".join(lines))
    os.replace(tmp, path)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[1].strip())
    ap.add_argument("--ref", help="nvim-lspconfig release tag (default: the latest release)")
    ap.add_argument("--output", default=os.path.normpath(_OUTPUT), help="generated JSON (default: %(default)s)")
    ap.add_argument("--registry", default=_REGISTRY, help="mason registry for the report (default: %(default)s)")
    ap.add_argument("--no-registry", action="store_true", help="skip the report against the mason registry")
    args = ap.parse_args()

    ref = args.ref or latest_tag()
    commit, configs = fetch_configs(ref)
    commands: dict[str, list[str]] = {}
    kinds: dict[str, str] = {}
    groups: dict[str, list[str]] = {}
    for name in sorted(configs):
        kind, value = extract(name, configs[name])
        kinds[name] = kind
        if kind in ("list", "rpc_start"):
            commands[name] = value  # type: ignore[assignment]
        label = {"alias": f"{name} -> {value}", "rpc_start": f"{name}: {' '.join(value or [])}"}.get(kind, name)
        if kind in ("computed_table", "other", "empty_list"):
            label = f"{name}: {_ws(str(value))[:100]}"
        groups.setdefault(kind, []).append(label)

    write_json(args.output, ref, commit, commands)
    out = [f"nvim-lspconfig {ref} ({commit}): {len(configs)} configs in lsp/, {len(commands)} commands written "
           f"to {args.output}",
           f"  plain list: {len(groups.get('list', []))}, fixed vim.lsp.rpc.start: {len(groups.get('rpc_start', []))}"]
    out += _group("taken from a fixed vim.lsp.rpc.start function", groups.get("rpc_start", []))
    out += _group("skipped: cmd is another Lua function", groups.get("function", []))
    out += _group("skipped: cmd table with computed parts", groups.get("computed_table", []))
    out += _group("skipped: cmd is a variable or a call", groups.get("other", []))
    out += _group("skipped: cmd is an empty list", groups.get("empty_list", []))
    out += _group("skipped: alias of another config", groups.get("alias", []))
    out += _group("skipped: no cmd", groups.get("no_cmd", []))
    out += _group("skipped: no config table", groups.get("no_table", []))
    if not args.no_registry:
        out += [""] + registry_report(fetch_registry(args.registry), commands, kinds)
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
