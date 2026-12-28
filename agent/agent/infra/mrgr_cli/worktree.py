"""`mrgr worktree ...` — this agent session's isolated workspace of a managed repository.

The workspace is the agent's own: nothing in it reaches the branch until it is handed
in (`commit`) and the user accepts it. It is brought up to date with the branch
automatically at the start of each request."""

import sys
from typing import Optional

from .client import CallError, call, rpc, rpc_raw
from .output import col, refuse_if

CONTAINER = "container"
WORKTREE = "worktree"  # this session's own worktree (a team doer's: its task's), bound by the server


def _own_worktree():
    return (WORKTREE,)


def _chain_conflicts() -> dict:
    """Handed-in changes that conflict with the branch (would after a rebase, or already do):
    {changes: [...], hint}; empty when none (or the check failed)."""
    try:
        return rpc_raw(*_own_worktree(), call("chain_conflicts"), timeout=None) or {}
    except CallError as exc:
        print(f"(could not check the handed-in changes for conflicts: {exc})", file=sys.stderr)
        return {}


def _print_chain_conflicts(chain: dict, out=sys.stdout) -> None:
    for c in chain["changes"]:
        print(f"  {c['change_id'][:12]}  {c.get('title') or '(no description)'}  [{', '.join(c.get('files') or [])}]", file=out)
    print(chain.get("hint") or "", file=out)


def cmd_worktree_list() -> None:
    workspace = rpc(CONTAINER, "workspace")
    refuse_if(workspace)
    main_path = rpc(CONTAINER, "workspace", call("get_sandbox")).get("cwd") or ""
    print(f"  {'WORKTREE':<36}  {'BRANCH':<16}  PATH")
    print(f"  {'─'*36}  {'─'*16}  {'─'*30}")
    print(f"  {col('branch (user)', 36)}  {col(workspace.get('name') or '', 16)}  {main_path}")
    for w in (workspace.get("worktrees") or {}).values():
        print(f"  {col(w['name'], 36)}  {col(w.get('branch') or '', 16)}  {w.get('path') or ''}")


def cmd_worktree_status() -> None:
    st = rpc(*_own_worktree(), call("refresh"), timeout=None)
    refuse_if(st)
    changes = st.get("changes", 0)
    behind = st.get("behind", 0)
    conflicts = rpc(*_own_worktree(), call("list_conflict_files"), timeout=None) or []
    handed = st.get("handed_in", 0)
    last = st.get("last_handed_in") or ""
    print(f"Branch:              {st.get('branch') or '?'}")
    if st.get("resolving"):
        print(f"Resolving:           {st['resolving']} is open in your folder: fix its markers, then\n"
              "                     `mrgr task resolve --done` (or `--abort`). Your work not handed in is put aside.")
    if handed:
        print(f"Waiting for review:  {handed} change(s) you handed in (latest: {last!r}). They are safe:")
        print("                     your files still contain that work; the user reviews it as diffs.")
        try:
            commits = rpc(*_own_worktree(), "commits") or {}
        except CallError:
            commits = {}
        for c in commits.values():
            title = (c.get("description") or "").splitlines()[0] if c.get("description") else "(no description)"
            files = ", ".join(f.get("path", "") for f in c.get("files") or [])
            print(f"                     {c['change_id']}  {title}  [{files}]")
    else:
        print("Waiting for review:  nothing")
    if changes:
        print(f"Not handed in:       {changes} file(s) changed since your last hand-in")
    else:
        print("Not handed in:       nothing — your files match what you handed in. Your edits were NOT lost;")
        print("                     do not edit again just to create a diff.")
    print(f"Branch changes:      {f'{behind} file(s) changed on the branch; brought in automatically when possible' if behind else 'none (up to date)'}")
    chain = _chain_conflicts() if handed else {}
    if chain.get("changes"):
        print("Conflicted changes:  handed-in changes that conflict with the branch (conflicted files in [ ]):")
        _print_chain_conflicts(chain)
    if conflicts:
        print("Conflicted files (resolve the markers, then re-run your command):")
        for f in conflicts:
            print(f"  {f}")
    elif handed and not changes and not chain.get("changes"):
        print("\nYour work for this request is handed in. Report to the user and stop.")


def cmd_worktree_conflicts() -> None:
    refreshed = rpc(*_own_worktree(), call("refresh"), timeout=None)
    refuse_if(refreshed)
    resolving = (refreshed or {}).get("resolving")
    if resolving:
        print(f"Resolving {resolving}: fix the markers of its files, then `mrgr task resolve --done`\n"
              "(or `mrgr task resolve --abort`).")
    files = rpc(*_own_worktree(), call("list_conflict_files"), timeout=None)
    chain = _chain_conflicts()
    if not files and not chain.get("changes"):
        print("No conflicts")
    if chain.get("changes"):
        print("Handed-in changes that conflict with the branch (conflicted files in [ ]):")
        _print_chain_conflicts(chain)
        if files:
            print("\nFiles with conflict markers in your folder:")
    for f in files:
        print(f)


def _worktree_failure(exc: CallError, retry: str, handing_in: bool = False) -> None:
    files = exc.fields.get("files") or []
    if exc.code == "ChainConflictError":
        print("NOT handed in: handed-in changes conflict with the branch (conflicted files in [ ]); new work\n"
              "would sit on the conflict. Your files were not touched.", file=sys.stderr)
        _print_chain_conflicts({"changes": exc.fields.get("changes") or [], "hint": exc.fields.get("hint") or ""},
                               out=sys.stderr)
        sys.exit(1)
    if handing_in and exc.code == "SyncConflictError":
        print("NOT handed in: the branch changed meanwhile (the user's edits or work they accepted) and\n"
              "your changes conflict with it. Your workspace is now up to date with the branch; these\n"
              "files contain conflict markers (<<<<<<< ======= >>>>>>>):", file=sys.stderr)
        for f in files:
            print(f"  {f}", file=sys.stderr)
        print(f"\nResolve them (keep both intents, remove every marker), then hand in again:\n  {retry}", file=sys.stderr)
        sys.exit(1)
    print(f"error: {exc}", file=sys.stderr)
    for f in files:
        print(f"  {f}", file=sys.stderr)
    hints = {
        "ConflictMarkersError": "These files still have conflict markers (<<<<<<< ======= >>>>>>>).\n"
                                "Resolve them (keep both intents, remove every marker), then re-run:",
        "SyncConflictError": "Your workspace is up to date, but these files now contain conflict markers\n"
                             "between your work and the branch. Resolve them, then continue; hand in with:",
    }
    if exc.code in hints:
        print(f"\n{hints[exc.code]}\n  {retry}", file=sys.stderr)
    sys.exit(1)


def cmd_worktree_commit(message: str, summary: Optional[str] = None) -> None:
    try:
        args = (message,) if summary is None else (message, summary)
        result = rpc_raw(*_own_worktree(), call("commit", *args), timeout=None)
    except CallError as exc:
        _worktree_failure(exc, f"mrgr worktree commit {message!r}", handing_in=True)
    refuse_if(result)
    if not isinstance(result, dict):  # older agent
        result = {"files": result or 0}
    files = result.get("files", 0)
    title = result.get("title") or ""
    if not files and summary is not None and result.get("handed_in"):
        print("Nothing new to hand in; the summary of your handed-in changes is updated.")
        return
    if not files:
        print("Nothing to hand in: your files match what you already handed in"
              + (f" ({title!r} is waiting for the user's review)" if title else "") + ".\n"
              "Your work was NOT lost — it is still in your files. Do not edit again and do not run commit again.\n"
              "Report to the user and stop.")
        return
    print(f"Handed in ({files} file(s)) as {title!r}: the change is waiting for the user's review.\n"
          "Your files keep this work (a later `mrgr worktree status` shows \"Not handed in: nothing\" — that is\n"
          "expected, nothing was lost). The request is done: report to the user and stop.")


def cmd_worktree_sync() -> None:
    try:
        files = rpc_raw(*_own_worktree(), call("sync"), timeout=None)
    except CallError as exc:
        _worktree_failure(exc, 'mrgr worktree commit "<message>"')
    refuse_if(files)
    if files:
        print(f"Synced: {files} file(s) changed on the branch were brought in. Your own edits are kept\n"
              "(not handed in yet, if any). No need to sync again.")
    st = rpc(*_own_worktree(), call("refresh"), timeout=None) or {}
    if st.get("resolving") and st.get("behind"):
        print(f"Not brought in: a resolve is open on {st['resolving']}. The branch comes in after\n"
              "`mrgr task resolve --done` (or `--abort`); until then your folder stays on its old state.")
    chain = _chain_conflicts()
    if chain.get("changes"):
        if st.get("resolving"):
            print("Handed-in changes that conflict (conflicted files in [ ]):")
        elif st.get("behind"):
            print("Not brought in: these handed-in changes would conflict with the branch (conflicted files in [ ]).\n"
                  "The task is delivered: its changes are not rebased while they wait in the user's Review.")
        else:
            print(("Your handed-in" if files else "Your folder matches the branch, but your handed-in")
                  + " changes below conflict with it now (conflicted files in [ ]):")
        _print_chain_conflicts(chain)
        return
    if not files:
        print("Nothing to bring in: your workspace already matches the branch. Your files were not touched.")
