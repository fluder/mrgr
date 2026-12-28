"""`mrgr workspace diff` — the user's saved uncommitted edits in the project workspace (read only)."""

import re

from .client import call, rpc
from .output import fail, refuse_if


def cmd_workspace_diff(paths: list, stat: bool = False, lines: str | None = None) -> None:
    kw = {"paths": list(paths or []), "stat": bool(stat)}
    if lines is not None:
        if not re.fullmatch("[0-9]+", lines) or int(lines) < 1:
            fail("--lines: a whole number above 0")
        kw["lines"] = int(lines)
    result = rpc("workspace", call("diff", **kw))
    refuse_if(result)
    if result.get("none"):
        print("No uncommitted changes.")
        return
    _print_diff(result, bool(stat))


def _print_diff(result: dict, stat: bool) -> None:
    """`workspace diff`: the files with their line counts, then the diff (same layout as task diff)."""
    total = len(result["files"]) + result["more_files"]
    print(f"Uncommitted changes in the project workspace, {total} file(s):")
    print("Files:" if result["files"] else "No file changes.")
    for f in result["files"]:
        counts = ("binary" if f["binary"] else "too large to compare" if f.get("too_large")
                  else f"+{f['added']} -{f['removed']}")
        left = f["lines"] - f["shown"]
        note = f"  [{'cut' if f['shown'] else 'not shown'}: {left} of {f['lines']} lines left out]" if left and not stat else ""
        print(f"  {f['type']}  {counts:<11}  {f['path']}{note}")
    if result["more_files"]:
        print(f"  ... and {result['more_files']} more file(s): give a folder, or --lines=<n>")
    if result["diff"]:
        print()
        print(result["diff"])
    left_out = result["left_out"]
    if left_out["files"] and not stat:
        print(f"\nLeft out: {left_out['lines']} lines of {left_out['files']} file(s). "
              f"To read one: mrgr workspace diff --lines={left_out['limit']} -- <path>")
