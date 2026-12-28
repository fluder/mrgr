"""`mrgr team …`, `mrgr msg …`, `mrgr notes …`, `mrgr inbox …` — for team members.

Everything acts as the calling member (bound on the server to this agent session)."""

import base64
import os
import re
import shutil
import sys

from .client import call, rpc, rpc_raw
from .output import fail, print_added, refuse_if
from .output import col

TEAM = "team"


def run_command(args: dict) -> None:
    """Run a team-member command. `args` as docopt gives them; the groups that aren't called may be missing."""
    if args.get("team"):
        if args["list"]:
            cmd_team_list()
        elif args["settings"]:
            cmd_team_settings()

    elif args.get("usage"):
        cmd_usage()

    elif args.get("now"):
        cmd_now()

    elif args.get("msg"):
        if args["send"]:
            cmd_msg_send(args["<to>"], " ".join(args["<text>"]), urgent=bool(args["--urgent"]),
                         files=args["--file"])
        elif args["confirm"]:
            cmd_msg_confirm(args["<id>"])
        elif args["ack"]:
            cmd_msg_ack(args["<id>"])
        elif args["react"]:
            cmd_msg_react(args["<id>"], args["<emoji>"])
        elif args["ask"]:
            cmd_msg_ask(args["<to>"], " ".join(args["<text>"]), args["--advice"] or "", args["--answer"], bool(args["--stops-work"]))
        elif args["questions"]:
            cmd_msg_questions()
        elif args["change"]:
            print(rpc(TEAM, call("change_question", args["<id>"], " ".join(args["<text>"]), advice=args["--advice"],
                                 answers=args["--answer"], stops_work=bool(args["--stops-work"]))))
        elif args["withdraw"]:
            print(rpc(TEAM, call("withdraw_question", args["<id>"])))
        elif args["reopen"]:
            print(rpc(TEAM, call("reopen_question", args["<id>"])))

    elif args.get("notes"):
        if args["write"]:
            cmd_notes_write(" ".join(args["<text>"]))
        elif args["log"]:
            cmd_notes_log(" ".join(args["<text>"]))
        elif args["history"]:
            cmd_notes_history(args.get("--search") or "", args.get("--since") or "")
        elif args["set"] or args["append"]:
            cmd_notes_section(args["<section>"], " ".join(args["<text>"]), append=bool(args["append"]))
        else:
            cmd_notes_show()

    elif args.get("inbox"):
        if args["list"]:
            cmd_inbox_list()

    elif args.get("queue"):
        for action in ("add", "list", "remove", "priority", "hold", "release", "kb", "stats"):
            if args[action]:
                cmd_queue(action, args)
                break

    elif args.get("submit"):
        cmd_submit(" ".join(args["<words>"]), bool(args.get("--blocked")), list(args.get("--file") or []))

    elif args.get("kb"):
        for action in ("list", "search", "add", "update", "remove", "pin", "unpin"):
            if args[action]:
                cmd_kb(action, args)
                break

    elif args.get("reminder"):
        for action in ("list", "show", "set", "in", "at", "every", "on", "off", "remove"):
            if args[action]:
                cmd_reminder(action, args)
                break

    elif args.get("task"):
        for action in ("list", "search", "show", "diff", "new", "start", "switch", "assign", "done", "own", "parent", "watch",
                       "unwatch", "comment", "note", "description", "rename", "tag", "close", "reopen", "pause", "resume", "transfer", "deliver", "withdraw", "drop",
                       "describe", "squash", "split", "move", "dropped", "restore", "reset", "resolve"):
            if args[action]:
                cmd_task(action, args)
                if action in ("deliver", "transfer"):
                    print_command_reminder(f"task.{action}")
                break


def cmd_team_list() -> None:
    members = rpc(TEAM, call("members"))
    # The task id is never cut (the column is as wide as the longest id); the role is cut instead.
    doer_width = max(len("DOER ON"), *(len(m.get("doer_task") or "-") for m in members or [{}]))
    print(f"  {'MEMBER':<20}  {'STATE':<8}  {'DOER ON':<{doer_width}}  {'INBOX':>5}  ROLE")
    print(f"  {'─'*20}  {'─'*8}  {'─'*doer_width}  {'─'*5}  {'─'*30}")
    for m in members or []:
        name = m["name"] + (" (you)" if m.get("you") else "")
        state = m.get("state") if m.get("on") else "off"
        doer = m.get("doer_task") or "-"
        line = f"  {col(name, 20)}  {col(state or '', 8)}  {doer:<{doer_width}}  {m.get('inbox', 0):>5}  "
        print(line + _fit(m.get("role") or "", len(line)))


def _fit(text: str, used: int) -> str:
    """On a terminal, cut `text` to the rest of the line after `used` columns (not when fewer than 20
    are left: then it wraps); when piped, no width is known and the full text is printed."""
    width = shutil.get_terminal_size().columns - used if sys.stdout.isatty() else 0
    return col(text, width).rstrip() if width >= 20 else text


def cmd_team_settings() -> None:
    rows = rpc(TEAM, call("settings"))
    print("Team settings in effect for you (read only; the user changes them in the team's settings):")
    current = None
    for r in rows or []:
        head = ("Project" if r["level"] == "project" else "Sessions") + f" / {r['group']}"
        if head != current:
            current = head
            print(f"\n{head}")
        source = {"default": "default", "team": f"team (default {r['default']})",
                  "yours": f"your override (default {r['default']})", "project": "this project"}.get(r["source"], r["source"])
        tag = ", at session start" if r.get("at_session_start") else ""
        print(f"  {col(r['key'], 24)}  {col(str(r['value']) + ' ' + (r.get('unit') or ''), 18)}  {source}{tag}  - {r['name']}: {r['desc']}")


def _tokens(n: int) -> str:
    """Compact count, as in the Team UI: 950, 1.2k, 60k, 3.4M."""
    if n < 1000:
        return str(n)
    v, unit = (n / 1000, "k") if n < 999_500 else (n / 1_000_000, "M")
    return f"{round(v, 1) if v < 10 else round(v)}{unit}".replace(".0", "")


def cmd_now() -> None:
    print(rpc(TEAM, call("now")))


def cmd_usage() -> None:
    u = rpc(TEAM, call("usage"))
    print(f"Daily token limits, today = {u['day']} (UTC; at {u.get('warn_percent', 80)}% a warning, at 100% new work waits, the user is never paused):")
    if not u["limits"]:
        print("  none set")
    for line in u["limits"]:
        pct = line["used"] * 100 // line["limit"]
        print(f"  {col(line['name'], 24)}  {_tokens(line['used']):>6} / {_tokens(line['limit']):<6} {pct:>3}%  {line['state']}")
    print("\nTokens spent by member (cached = read from the prompt cache; non-cached = the rest):")
    print(f"  {col('MEMBER', 24)}  {'TODAY':>30}  {'TOTAL':>30}")
    if not u["members"]:
        print("  nothing yet")
    split = lambda s: f"{_tokens(s['cached'])} cached · {_tokens(s['non_cached'])} non-cached"
    for r in u["members"]:
        print(f"  {col(r['name'], 24)}  {split(r['today']):>30}  {split(r['total']):>30}")


_PIECE = 256 * 1024  # raw bytes per upload call (one websocket frame, base64-encoded)
_MAX_FILE = 20 * 1024 * 1024
_MAX_FILES = 10


def _attach(path: str) -> str:
    """Upload one file (read here, inside the member's jail); a file it got in
    `inbox/<message-id>/<name>` is forwarded by reference instead (no new copy)."""
    real = os.path.realpath(path)
    if not os.path.isfile(real):
        fail(f"no such file: {path}")
    size = os.path.getsize(real)
    if size > _MAX_FILE:
        fail(f"{path}: file too big ({size / 1048576:.1f} MB); max 20 MB per file")
    parent = os.path.dirname(real)
    if os.path.basename(os.path.dirname(parent)) == "inbox":
        ref = rpc(TEAM, call("attachment_ref", os.path.basename(parent), os.path.basename(real)))
        if ref:
            return ref
    att_id = rpc(TEAM, call("upload_begin", os.path.basename(real), size))
    with open(real, "rb") as f:
        while True:
            piece = f.read(_PIECE)
            if not piece:
                break
            rpc(TEAM, call("upload_append", att_id, base64.b64encode(piece).decode("ascii")))
    return rpc(TEAM, call("upload_finish", att_id))


def cmd_msg_send(to: str, text: str, urgent: bool = False, files: list[str] | None = None) -> None:
    files = list(files or [])
    if len(files) > _MAX_FILES:
        fail(f"too many files ({len(files)}); max {_MAX_FILES} per message")
    if not text.strip() and not files:
        fail("empty message: give a text or --file")
    ids = [_attach(p) for p in files]
    print(rpc(TEAM, call("send", to, text, urgent=urgent, files=ids)))


def cmd_msg_confirm(draft_id: str) -> None:
    print(rpc(TEAM, call("confirm", draft_id)))


def cmd_msg_ack(msg_id: str) -> None:
    print(rpc(TEAM, call("ack", msg_id)))


def cmd_msg_react(msg_id: str, emoji: str) -> None:
    print(rpc(TEAM, call("react", msg_id, emoji)))


def cmd_msg_ask(to: str, text: str, advice: str, answers: list[str], stops_work: bool) -> None:
    if not text.strip():
        fail("empty question: give a text")
    print(rpc(TEAM, call("ask", to, text, advice=advice, answers=answers, stops_work=stops_work)))


def cmd_msg_questions() -> None:
    rows = rpc(TEAM, call("questions"))
    if not rows:
        print("no open questions")
    for q in rows:
        print(f"{q['id']} at {q['at']}{' (stops work)' if q['stops_work'] else ''}: {q['text']}")
        if q["advice"]:
            print(f"  advice: {q['advice']}")
        if q["answers"]:
            print(f"  answers: {' / '.join(q['answers'])}")


def cmd_notes_write(text: str) -> None:
    print(rpc(TEAM, call("note", text)))


def cmd_notes_section(section: str, text: str, append: bool = False) -> None:
    print(rpc(TEAM, call("note_section", section, text, append=append)))


def cmd_notes_log(text: str) -> None:
    print(rpc(TEAM, call("note_log", text)))


def cmd_notes_history(search: str = "", since: str = "") -> None:
    print(rpc(TEAM, call("note_history", search, since)))


def cmd_notes_show() -> None:
    note = rpc(TEAM, call("read_note"))
    print(note or "(no state note yet)")


def cmd_inbox_list() -> None:
    items = rpc(TEAM, call("inbox"))
    if not items:
        print("Inbox: empty (messages are delivered to you between turns)")
        return
    for i in items:
        held = " (held: rounds limit)" if i.get("state") == "held" else ""
        print(f"- [{i.get('at')}] from {i.get('from')}{held}: {i.get('text')}")


def _print_resolve(result: dict) -> None:
    title = f"{result.get('change_id', '')[:12]} '{result.get('title') or ''}'"
    line = lambda c: f"  {c['change_id'][:12]}  {c.get('title') or '(no description)'}  [{', '.join(c.get('files') or [])}]"
    if result.get("action") == "open":
        print(f"Resolving {title}: your folder now shows that change, with conflict markers in:")
        for f in result.get("files") or []:
            print(f"  {f}")
        print("Your work not handed in is put aside until you finish. Fix the markers (keep both intents,\n"
              "remove every <<<<<<< ======= >>>>>>> line), then `mrgr task resolve --done`;\n"
              "`mrgr task resolve --abort` puts the folder back as it was.")
        if result.get("later"):
            print("Conflicted after it (a fix here often clears them):")
            for c in result["later"]:
                print(line(c))
    elif result.get("action") == "done":
        print(f"Resolved {title}: the fix is in that change; later changes and your work not handed in are back on top.")
        if result.get("next"):
            print("Next conflicted change (`mrgr task resolve` opens it):")
            for c in result["next"]:
                print(line(c))
        else:
            print("Task clean: no handed-in change conflicts any more.")
    else:
        print(f"Aborted: the folder is back as it was before `resolve` ({title} unchanged).")


def _cmd_resolve(args: dict) -> None:
    """`mrgr task resolve [--change=<c>] | --done | --abort` in this agent's own folder."""
    from .worktree import _own_worktree
    if args.get("--done") and args.get("--abort"):
        fail("give --done or --abort, not both")
    if args.get("--done"):
        action, result = "done", rpc(*_own_worktree(), call("resolve_submit"), timeout=None)
    elif args.get("--abort"):
        action, result = "abort", rpc(*_own_worktree(), call("resolve_abort"), timeout=None)
    else:
        change = (list(args.get("--change") or []) or [""])[0]
        action, result = "open", rpc(*_own_worktree(), call("resolve_start", change), timeout=None)
    _print_resolve({"action": action, **(result or {})})


def _still_conflicted() -> str:
    """After a rewrite: the handed-in changes still conflicted ("" when none)."""
    from .worktree import _chain_conflicts
    items = _chain_conflicts().get("changes") or []
    if not items:
        return ""
    return ("\nStill conflicted: " + "; ".join(f"{c['change_id'][:12]} '{c.get('title') or ''}' [{', '.join(c.get('files') or [])}]"
                                              for c in items)
            + ". `mrgr task resolve` opens the first one.")


def _cmd_rewrite_own(action: str, args: dict) -> None:
    """`mrgr task describe|squash|split|drop . …`: a regular agent session's own handed-in
    changes, each rewritten through its commit in the folder (a team task folder goes by its
    task id)."""
    from .worktree import _own_worktree
    changes = list(dict.fromkeys(c.strip() for c in (args.get("--change") or []) if c and c.strip()))
    if not changes:
        fail(f"give the change{'s' if action == 'drop' else ''} to {action}: --change=<c> (from `mrgr worktree status`/Review)")
    known = rpc(*_own_worktree(), "commits") or {}
    missing = [c for c in changes if c not in known]
    if missing:
        fail(f"no handed-in change {missing[0]!r} in this folder (`mrgr worktree status` lists them)")

    def on(change: str, method: str, *a, **kw):
        # {"method": …}: a change id is one step of the chain, as given.
        return rpc(*_own_worktree(), "commits", {"method": change}, call(method, *a, **kw), timeout=None)

    one = changes[0]
    if action == "describe":
        text = f"change {on(one, 'describe', ' '.join(args.get('<text>') or []))} described"
    elif action == "squash":
        src, dst = on(one, "squash", args.get("--into") or "")
        text = f"folded '{src}' into '{dst}'"
    elif action == "split":
        text = on(one, "split", list(args.get("<paths>") or []), args.get("--message") or "")
    else:
        text = f"dropped {', '.join(on(one, 'drop', strict=True, also=changes[1:]))}: deleted for good"
    print(text + _still_conflicted())


def _print_task_files(files: list | None, indent: str) -> None:
    """`task show`: the files of the description / a comment, with the path of the reader's copy."""
    for i, f in enumerate(files or [], 1):
        print(f"{indent}file {i}: {f['name']} ({f['size']}): {f['path']}")


def cmd_task(action: str, args: dict) -> None:
    if action == "resolve":
        _cmd_resolve(args)
        return
    if args.get("<id>") == "." and action in ("describe", "squash", "split", "drop"):
        _cmd_rewrite_own(action, args)
        return
    kw = {
        "task_id": args.get("<id>") or "", "member": args.get("<member>") or "",
        "text": " ".join(args.get("<text>") or []), "title": args.get("--title") or args.get("<title>") or "",
        "ref": args.get("--ref") or "", "parent": args.get("--parent") or args.get("<story>") or "",
        "note": args.get("--note") or "", "hand_back": bool(args.get("--hand-back")),
    }
    if action in ("new", "start") and args.get("--description"):
        kw["description"] = args["--description"]
    if action == "new":
        kw["no_story"], kw["force"] = bool(args.get("--no-story")), bool(args.get("--force"))
        if args.get("--tag"):
            kw["tags"] = list(args["--tag"])
    if action == "tag":
        kw["tags"], kw["remove"] = list(args.get("<tags>") or []), bool(args.get("--remove"))
    if action == "list":
        kw["closed"] = bool(args.get("--closed"))
    if action == "search":
        kw["text"] = " ".join(args.get("<words>") or [])
    if action == "comment" and (args.get("--edit") or args.get("--remove")):
        kw["edit"], kw["remove"] = bool(args.get("--edit")), bool(args.get("--remove"))
    files = list(args.get("--file") or []) if action in ("new", "comment", "description") else []
    if len(files) > _MAX_FILES:
        fail(f"too many files ({len(files)}); max {_MAX_FILES} per post")
    if files:
        kw["files"] = [_attach(p) for p in files]
    if action in ("drop", "describe", "squash", "split", "move", "restore"):
        kw["changes"] = list(args.get("--change") or [])
    if action == "diff":
        kw["changes"], kw["paths"] = list(args.get("--change") or []), list(args.get("<paths>") or [])
        kw["stat"] = bool(args.get("--stat"))
        if args.get("--lines") is not None:
            if not re.fullmatch("[0-9]+", args["--lines"]) or int(args["--lines"]) < 1:
                fail("--lines: a whole number above 0")
            kw["lines"] = int(args["--lines"])
    if action in ("squash", "move"):
        kw["into"] = args.get("--into") or ""
    if action == "split":
        kw["paths"] = list(args.get("<paths>") or [])
        kw["message"] = args.get("--message") or ""
    result = rpc(TEAM, call("task", action, **kw))
    if action == "note" and isinstance(result, dict):
        if not result.get("note"):
            print(f"Task {result['task']} has no note yet: `mrgr task note {result['task']} \"<text>\"` writes it.")
            return
        print(f"Task note of {result['task']} (by {result.get('by') or '?'}, {result.get('at') or '?'}):")
        print(result["note"])
        return
    if action in ("list", "search"):
        if not result:
            print("Nothing found." if action == "search" else "No tasks." if args.get("--closed") else "No open tasks.")
            return
        # The id is never cut (the column is as wide as the longest id); on a terminal the title is
        # cut to the rest of the line instead. `search`: most similar first, with the score (about 1.0 = the same words).
        id_width = max(len("TASK"), *(len(t["id"]) + (2 if t.get("you_hold") else 0) for t in result))
        score = "SCORE  " if action == "search" else ""
        print(f"  {score}{'TASK':<{id_width}}  {'HOLDER':<12}  {'OWNER':<10}  {'STATE':<10}  TITLE")
        for t in result:
            state = "closed" if t.get("closed") else "paused" if t.get("paused") else "delivered" if t.get("delivered") \
                else ("held" if t.get("holder") else "open")
            mark = " *" if t.get("you_hold") else ""
            line = (f"  {t['score']:<5.2f}  " if action == "search" else "  ") \
                + f"{t['id'] + mark:<{id_width}}  {col(t.get('holder') or '-', 12)}  {col(t.get('owner') or '', 10)}  {col(state, 10)}  "
            tags = f"[{', '.join(t['tags'])}] " if t.get("tags") else ""
            print(line + _fit(tags + (t.get("title") or ""), len(line)))
        return
    if action == "diff":
        refuse_if(result)
        _print_diff(result, bool(args.get("--stat")))
        return
    if action == "dropped":
        if not result:
            print("Nothing to restore: no changes of this task were dropped.")
            return
        print("Dropped changes of this task (newest first); `mrgr task restore <id> --change=<commit>`:")
        for c in result:
            reason = f"  — {c['reason']}" if c.get("reason") else ""
            print(f"  {c['commit_id'][:12]}  {c.get('title') or '(no description)'}  [{len(c.get('files') or [])} file(s)]{reason}")
        return
    if action == "show" and (args.get("--versions") or args.get("--version")):
        versions = result.get("versions") or []
        if not versions:
            print(f"Task {result['id']} has no description yet.")
            return
        if args.get("--versions"):
            print(f"Description versions of {result['id']} (`mrgr task show {result['id']} --version=<n>` prints one):")
            for n, v in enumerate(versions, 1):
                first = (v["text"].splitlines() or [""])[0]
                print(f"  {n}  [{v['at']}] {v['who']}" + ("  (current)" if n == len(versions) else "") + f"  {first[:80]}")
            return
        try:
            n = int(args["--version"])
        except ValueError:
            fail(f"--version: a number from 1 to {len(versions)}")
        if not 1 <= n <= len(versions):
            fail(f"task {result['id']} has {len(versions)} description version(s): --version=1..{len(versions)}")
        v = versions[n - 1]
        print(f"Description of {result['id']}, version {n} of {len(versions)} (by {v['who']}, {v['at']})"
              + (" — current" if n == len(versions) else " — read-only, not current") + ":")
        print("  " + v["text"].replace("\n", "\n  "))
        _print_task_files(v.get("files"), "  ")
        return
    if action == "show":
        print(f"Task:      {result['id']}  {result.get('title') or ''}")
        print(f"Owner:     {result.get('owner')}    Assignee: {result.get('assignee') or '-'}    Holder: {result.get('holder') or '-'}")
        if result.get("ref"):
            print(f"Ref:       {result['ref']}")
        if result.get("parent"):
            print(f"Parent:    {result['parent']}")
        if result.get("tags"):
            print(f"Tags:      {', '.join(result['tags'])}")
        if result.get("folder"):
            print(f"Folder:    {result['folder']}")
        print(f"State:     {'closed' if result.get('closed') else 'delivered' if result.get('delivered') else 'open'}")
        if result.get("paused"):
            print(f"Paused:    by {result.get('paused_by') or '?'} at {result.get('paused_at') or '?'}: {result['paused']}")
        if result.get("description"):
            versions = result.get("versions") or []
            if len(versions) > 1:
                print(f"Description (edited: version {len(versions)} by {versions[-1]['who']} at {versions[-1]['at']};"
                      f" `mrgr task show {result['id']} --versions` lists them):")
            else:
                print(f"Description (by {(versions[-1]['who'] if versions else result.get('owner')) or '?'}):")
            print("  " + result["description"].replace("\n", "\n  "))
            _print_task_files(result.get("files"), "  ")
        if result.get("note"):
            print(f"Note:      {len(result['note']) // 4} tokens, by {result.get('note_by') or '?'} at {result.get('note_at') or '?'}"
                  f" (`mrgr task note {result['id']}` shows it)")
        if result.get("changes"):
            print("Handed in (waiting):")
            for c in result["changes"]:
                print(f"  {c['id']}  {c.get('title') or '(no description)'}  [{', '.join(c.get('files') or [])}]"
                      + (f"  CONFLICTS with the branch in: {', '.join(c['conflicted'])}" if c.get("conflicted") else ""))
            if result.get("conflict_hint"):
                print(result["conflict_hint"])
        tok = result.get("tokens")
        if tok:
            split = lambda s: f"{_tokens(s['cached'])} cached · {_tokens(s['non_cached'])} non-cached" if s else "?"
            print(f"Tokens:    {_tokens(tok['total'])} = {split(tok.get('total_split'))}"
                  f" (today {_tokens(tok['today'])} = {split(tok.get('today_split'))})")
            for p in tok.get("parts") or []:
                who = p["part"] if p["kind"] == "item" else p["kind"]
                print(f"  {col(who, 10)}  {col(p.get('member') or '-', 12)}  {col(p.get('state') or '-', 8)}  {_tokens(p['total']):>6}"
                      f"  (in {_tokens(p['input'])}, out {_tokens(p['output'])}, cache r {_tokens(p['cache_read'])}"
                      f" / w {_tokens(p['cache_write'])}, {p['turns']} turns, {p['estimated_turns']} est.)")
            if tok.get("rest"):
                print(f"  {col('earlier / unattributed', 34)}  {_tokens(tok['rest']):>6}")
        print("History:")
        for h in result.get("history") or []:
            edited = f" (edited {h['edited_at']})" if h.get("edited_at") else ""
            print(f"  [{h['at']}] {h['who']}: {h['event']}{edited}" + (f" — {h['text']}" if h.get("text") else ""))
            _print_task_files(h.get("files"), "    ")
        return
    print(result)


def _print_diff(result: dict, stat: bool) -> None:
    """`task diff`: the changes, the files with their line counts, then the diff."""
    changes = result["changes"]
    print(f"Task {result['id']}, {len(changes)} change(s):")
    for c in changes:
        print(f"  {c['id']}  {c.get('title') or '(no description)'}")
    if result.get("landed"):
        print(f"Already landed, not shown: {'; '.join(result['landed'])}")
    print("Files:" if result["files"] else "No file changes.")
    for f in result["files"]:
        counts = "binary" if f["binary"] else f"+{f['added']} -{f['removed']}"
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
              f"To read one: mrgr task diff {result['id']}{' --change=' + changes[0]['id'] if result.get('one') else ''}"
              f" --lines={left_out['limit']} -- <path>")


def cmd_queue(action: str, args: dict) -> None:
    raw = args.get("--priority") if action in ("add", "release") else args.get("<priority>")
    try:
        priority = int(raw) if raw not in (None, "") else None
    except ValueError:
        raise SystemExit(f"error: priority must be a whole number, not {raw!r}")
    files = list(args.get("--file") or []) if action in ("add", "release") else []
    if len(files) > _MAX_FILES:
        fail(f"too many files ({len(files)}); max {_MAX_FILES} per item")
    ids = [_attach(p) for p in files]
    result = rpc(TEAM, call("queue", action, task_id=args.get("<id>") or "",
                            text=" ".join(args.get("<words>") or []), item=args.get("<item>") or "",
                            priority=priority, brk=bool(args.get("--break")), hold=args.get("--hold") or "",
                            kb=list(args.get("<entries>") or []) if action == "kb" else
                            [x for x in (args.get("--kb") or "").replace(",", " ").split()],
                            now=bool(args.get("--now")), **({"files": ids} if ids else {})))
    if action == "stats":
        names = {"done": "items done", "blocked": "blocked submits", "follow_ups": "questions asked to a doer after its submit",
                 "kb_saved": "KB entries saved / updated", "kb_sent": "KB entries sent to doers"}
        for k, label in names.items():
            print(f"  {label:<44} {result.get(k, 0)}")
        return
    if action == "list":
        if not result:
            print("Your queue is empty.")
            return
        # The task id is never cut (the column is as wide as the longest id); the instruction is cut instead.
        task_width = max(len(i["task"]) for i in result)
        for i in result:
            mark = ("> running" if i.get("state") == "running" else "  next   " if i.get("next") else
                    "  BLOCKED" if i.get("blocked") else "  held   " if i.get("state") == "held" else "  queued ")
            flags = (" (interrupted)" if i.get("interrupted") else "") + \
                    (f" [kb: {', '.join('#' + k for k in i['kb'])}]" if i.get("kb") else "") + \
                    (f"\n             {'held' if i.get('state') == 'held' else 'waits'}: {i['hold_reason']}" if i.get("hold_reason") else "")
            line = f"{mark}  {i['id']}  p{i.get('priority', 0):<3} {i['task']:<{task_width}}  "
            print(line + _fit(i["instruction"], len(line)) + flags)
        return
    print(result)


def cmd_submit(text: str, blocked: bool = False, files: list[str] | None = None) -> None:
    files = list(files or [])
    if len(files) > _MAX_FILES:
        fail(f"too many files ({len(files)}); max {_MAX_FILES} per submit")
    ids = [_attach(p) for p in files]
    print(rpc(TEAM, call("submit", text, blocked=blocked, **({"files": ids} if ids else {}))))


def cmd_kb(action: str, args: dict) -> None:
    kw = {"entry_id": args.get("<entry>") or "", "text": " ".join(args.get("<words>") or []),
          "kind": args.get("--kind") or "", "why": args.get("--why") or "", "from_user": bool(args.get("--from-user"))}
    if args.get("--tag"):
        kw["tags"] = list(args["--tag"])
    result = rpc(TEAM, call("kb", action, **kw))
    if action in ("list", "search"):
        if not result:
            print("No entries." if action == "list" else "Nothing found.")
            return
        for e in result:
            src = (" (from the user)" if e.get("from_user") else "") + (" [pinned]" if e.get("pinned") else "") \
                + "".join(f" [{t}]" for t in e.get("tags") or [])
            print(f"  #{e['id']}  [{e['kind']}]{src}  {e['text']}")
            if e.get("why"):
                print(f"           why: {e['why']}")
        return
    print(result)


def cmd_reminder(action: str, args: dict) -> None:
    result = rpc(TEAM, call("reminder", action, event=args.get("<event>") or "",
                            text=" ".join(args.get("<words>") or []), when=args.get("<when>") or "",
                            timer=args.get("<timer>") or ""))
    if action == "list":
        if not result:
            events = rpc(TEAM, call("reminder", "events")) or []
            print("No event reminders yet. Events: " + ", ".join(events))
        else:
            print(f"  {'EVENT':<22}  {'VERSION':>7}  {'SIZE':>5}  UPDATED")
            for r in result:
                by = "the user" if r.get("updated_by") == "user" else r.get("updated_by") or ""
                print(f"  {col(r['event'], 22)}  {r['version']:>7}  {r['chars']:>5}  {r.get('updated_at') or ''} by {by}")
        timers = rpc(TEAM, call("reminder", "timers")) or []
        if not timers:
            print("No timed reminders (`mrgr reminder in|at|every <when> <text>`).")
            return
        print(f"\n  {'ID':<6}  {'WHEN':<24}  {'ON':<3}  {'NEXT':<32}  TEXT")
        for t in timers:
            print(f"  {t['id']:<6}  {col(t['when'], 24)}  {'yes' if t['on'] else 'no':<3}  {col(t['next'] or '-', 32)}  {col(t['text'], 60)}")
        return
    if action == "show":
        if not result.get("text"):
            print(f"No reminder for {result['event']} yet (version 0). Set one with"
                  f" `mrgr reminder set {result['event']} \"<text>\"`.")
            return
        by = "the user" if result.get("updated_by") == "user" else result.get("updated_by") or ""
        print(f"Reminder ({result['event']}), version {result['version']}, {result.get('updated_at')} by {by}:")
        print(result["text"])
        return
    print(result)


def print_command_reminder(command: str) -> None:
    """After a successful `mrgr <command>`: the member's cmd.<command> note, if any. Silent for
    sessions that aren't team members."""
    try:
        text = rpc_raw(TEAM, call("command_reminder", command), timeout=5.0)
    except Exception:
        return
    if text:
        print_added(text)
