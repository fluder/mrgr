"""The full `mrgr` client: every command of the usage text (usage.py), read by docopt."""

import re
import sys

from docopt import docopt

from . import usage
from .client import set_command
from .browser import (
    cmd_browser_click, cmd_browser_content, cmd_browser_key, cmd_browser_list, cmd_browser_move,
    cmd_browser_navigate, cmd_browser_screenshot, cmd_browser_scroll, cmd_browser_status, cmd_browser_type,
    cmd_browser_attach, cmd_browser_detach, cmd_browser_downloads,
    cmd_browser_download, cmd_browser_drop, cmd_browser_upload, cmd_browser_console, cmd_browser_eval,
    cmd_browser_open, cmd_browser_close, cmd_browser_fps,
)
from .deployment import (
    cmd_deployment_control, cmd_deployment_deploy_branch, cmd_deployment_deploy_worktree, cmd_deployment_envs, cmd_deployment_status,
    cmd_deployment_stream,
)
from .network import cmd_browser_network
from .cdp import cmd_browser_cdp
from .output import install_marker_escaping, target_params
from .terminal import cmd_terminal_content, cmd_terminal_list, cmd_terminal_run, cmd_terminal_send
from .team import print_command_reminder, run_command
from .worktree import cmd_worktree_conflicts, cmd_worktree_list, cmd_worktree_commit, cmd_worktree_status, cmd_worktree_sync


def _command_help(doc: str, argv: list[str]) -> str | None:
    """Help for `mrgr <group> [<cmd>] --help`: the usage lines of that group/command, the
    options they use and the group's own notes sections. None means: print the full text."""
    words = argv[:argv.index("--")] if "--" in argv else argv
    if "-h" not in words and "--help" not in words:
        return None
    words = [w for w in words if not w.startswith("-")]
    sections: list[tuple[str, list[str]]] = []
    for line in doc.strip().splitlines():
        if line and not line[0].isspace() and line.endswith(":"):
            sections.append((line, []))
        elif sections:
            sections[-1][1].append(line)
    body = dict(sections)

    def matches(line: str, n: int) -> bool:
        tokens = line.split()[1:]
        return len(tokens) >= n and all(t == w or t.startswith("<") for t, w in zip(tokens, words[:n]))

    usage = []
    for n in range(len(words), 0, -1):
        usage = [line for line in body.get("Usage:", []) if line.strip() and matches(line, n)]
        if usage:
            break
    if not usage:
        return None
    used = " ".join(usage)
    options, keep = [], False
    for line in body.get("Options:", []):
        if line.strip().startswith("-"):
            names = [n.split("=")[0] for n in line.split()[:2] if n.startswith("--")]
            keep = any(re.search(re.escape(n) + r"(?![\w-])", used) for n in names)
        if keep and line.strip():
            options.append(line)
    out = ["Usage:", *usage]
    if options:
        out += ["", "Options:", *options]
    group = words[0].lower()
    for title, lines in sections:
        if title not in ("Usage:", "Options:") and group in title.lower():
            out += ["", title, *"\n".join(lines).rstrip().splitlines()]
    return "\n".join(out)


def main() -> None:
    install_marker_escaping()
    help_text = _command_help(usage.__doc__, sys.argv[1:])
    if help_text is not None:
        print(help_text)
        sys.exit(0)
    args = docopt(usage.__doc__)
    set_command(args, sys.argv[1:])

    if args["terminal"]:
        tid = args["<terminal_id>"]
        if args["list"]:
            cmd_terminal_list()
        elif args["content"]:
            cmd_terminal_content(tid, limit=int(args["--limit"] or 200), offset=int(args["--offset"] or 0))
        elif args["run"]:
            cmd_terminal_run(tid, " ".join(args["<command>"]), timeout=float(args["--timeout"] or 30))
        elif args["send"]:
            cmd_terminal_send(tid, " ".join(args["<keys>"]))

    elif args["android"]:
        from .android import (
            cmd_android_install, cmd_android_key, cmd_android_screenshot, cmd_android_shell, cmd_android_start,
            cmd_android_status, cmd_android_stop, cmd_android_swipe, cmd_android_tap, cmd_android_type,
        )
        if args["start"]:
            cmd_android_start(float(args["--wait"] or 900))
        elif args["status"]:
            cmd_android_status()
        elif args["stop"]:
            cmd_android_stop()
        elif args["screenshot"]:
            cmd_android_screenshot()
        elif args["tap"]:
            cmd_android_tap(int(args["<x>"]), int(args["<y>"]))
        elif args["swipe"]:
            cmd_android_swipe(int(args["<x>"]), int(args["<y>"]), int(args["<x2>"]), int(args["<y2>"]),
                              int(args["--ms"] or 300))
        elif args["type"]:
            cmd_android_type(" ".join(args["<text>"]))
        elif args["key"]:
            cmd_android_key(args["<key>"])
        elif args["install"]:
            cmd_android_install(args["<apk>"])
        elif args["shell"]:
            cmd_android_shell(" ".join(args["<command>"]))

    elif args["browser"]:
        bid = args["<browser_id>"]
        modifiers = int(args["--modifiers"] or 0)
        if args["list"]:
            cmd_browser_list()
        elif args["open"]:
            cmd_browser_open(args["<url>"])
        elif args["close"]:
            cmd_browser_close(bid)
        elif args["cdp"]:
            cmd_browser_cdp(bid)
        elif args["status"]:
            cmd_browser_status(bid)
        elif args["fps"]:
            cmd_browser_fps(bid, args["<fps>"])
        elif args["attach"]:
            cmd_browser_attach(bid)
        elif args["detach"]:
            cmd_browser_detach(bid)
        elif args["navigate"]:
            cmd_browser_navigate(bid, args["<url>"])
        elif args["content"]:
            cmd_browser_content(bid, args["--selector"] or [])
        elif args["screenshot"]:
            cmd_browser_screenshot(bid)
        elif args["click"]:
            cmd_browser_click(bid, target_params(args), args["--button"] or "left", bool(args["--double"]), modifiers)
        elif args["move"]:
            cmd_browser_move(bid, target_params(args))
        elif args["scroll"]:
            cmd_browser_scroll(
                bid, target_params(args), float(args["--dx"] or 0), float(args["--dy"] or 0), bool(args["--to"]),
                int(args["--steps"] or 0), float(args["--duration"] or 1000),
            )
        elif args["console"]:
            cmd_browser_console(bid, int(args["--limit"] or 200), args["--filter"] or "", bool(args["--clear"]))
        elif args["eval"]:
            files = args["--file"] or []
            if isinstance(files, str):
                files = [files]
            script = "\n".join(open(f).read() for f in files) if files else " ".join(args["<js>"])
            cmd_browser_eval(bid, script)
        elif args["type"]:
            cmd_browser_type(bid, " ".join(args["<text>"]))
        elif args["key"]:
            cmd_browser_key(bid, args["<key>"], modifiers)
        elif args["downloads"]:
            cmd_browser_downloads(bid)
        elif args["download"]:
            cmd_browser_download(bid, args["<url>"])
        elif args["upload"]:
            cmd_browser_upload(bid, args["<selector>"], args["<names>"])
        elif args["drop"]:
            cmd_browser_drop(bid, args["<selector>"], args["<names>"])
        elif args["network"]:
            cmd_browser_network(
                bid, int(args["--limit"] or 100), args["--filter"] or "", bool(args["--sse"]), bool(args["--clear"]),
            )

    elif args["deployment"]:
        env = args["<env>"]
        services = args["<services>"] or []
        if args["envs"]:
            cmd_deployment_envs()
        elif args["list"] or args["status"]:
            cmd_deployment_status(env, services)
        elif args["deploy"] and args["--branch"]:
            cmd_deployment_deploy_branch(env, services, verbose=bool(args["--verbose"]))
        elif args["deploy"]:  # --worktree is the default now (still accepted)
            cmd_deployment_deploy_worktree(env, services, verbose=bool(args["--verbose"]))
        elif args["logs"]:
            follow = bool(args["--follow"])
            for_seconds = int(args["--for"]) if args["--for"] else (60 if follow else None)
            cmd_deployment_stream(
                "logs", env, services,
                lines=int(args["--lines"] or 200),
                follow=follow,
                for_seconds=for_seconds,
            )
        elif args["stop"]:
            cmd_deployment_control("stop", env, services)
        elif args["restart"]:
            cmd_deployment_control("restart", env, services)

    elif args["worktree"]:
        if args["conflicts"]:
            cmd_worktree_conflicts()
        elif args["list"]:
            cmd_worktree_list()
        elif args["commit"] or args["merge"]:  # merge: the old name, still accepted
            cmd_worktree_commit(args["<message>"], args["--summary"])
            print_command_reminder("worktree.commit")
        elif args["status"]:
            cmd_worktree_status()
        elif args["sync"]:
            cmd_worktree_sync()

    else:
        run_command(args)
