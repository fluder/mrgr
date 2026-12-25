#!/usr/bin/env python3
"""Before an OLDER agent version is started: puts turns of an agent that were cut (the agent was killed
while they ran) back where that version reads them. This version keeps a running turn in
<chat>.running.jsonl, older ones in "current" of <chat>.json. There is no 0002 the agent runs: it still
reads the old form. Never run by the agent; needs only plain python3. Stop the agent first, and run
this before the older version starts.

    python3 back_0002_running_turns.py <local storage folder | one agent_sessions folder> [--write]

Without --write it only says what it would do. Nothing is deleted: <chat>.running.jsonl is renamed to
<chat>.running.jsonl.moved-back-<time>. Stopped in the middle: run it again. When one chat can't go
back, nothing is written for any chat.
"""
import glob
import json
import os
import sys
import time
import uuid

RUNNING = ".running.jsonl"


class Refused(Exception):
    pass


def sync(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def own(path, folder):
    """Run as root (docker run): give path the owner of the folder, else the agent can't save."""
    if os.geteuid() == 0:
        os.chown(path, os.stat(folder).st_uid, os.stat(folder).st_gid)


def read_lines(path):
    """The JSON objects of the file and how many lines are none (cut short by a kill)."""
    out, broken = [], 0
    with open(path, "rb") as f:
        for raw in f:
            try:
                line = json.loads(raw)
                int(line["seq"])
                out.append(line)
            except (ValueError, KeyError, TypeError):
                broken += bool(raw.strip())
    return out, broken


def read_turns(path):
    """{number: (turn as the older version keeps it, ids of the waiting messages it was made of)}."""
    lines, broken = read_lines(path)
    heads, events, took = {}, {}, {}
    try:
        for line in lines:  # the last one of each place counts
            seq = line["seq"]
            if line["i"] < 0:
                heads[seq], took[seq] = dict(line["prompt"]), set(line.get("took") or [])
            else:
                events.setdefault(seq, {})[line["i"]] = dict(line["event"])
    except (KeyError, TypeError, ValueError) as e:
        raise Refused(f"{path} has a line of an unknown form ({e!r}): move the file away and run this again") from e
    for seq in heads.keys() | events.keys():
        if seq not in heads or sorted(events.get(seq, {})) != list(range(len(events.get(seq, {})))):
            raise Refused(f"{path} is damaged, a part of turn {seq} is missing: move the file away and run this again "
                          "(the older version then doesn't show that turn)")
    return {seq: ({"seq": seq, **heads[seq], "events": [e for _, e in sorted(events.get(seq, {}).items())]}, took[seq])
            for seq in sorted(heads)}, broken


def same(a, b):
    return all(a.get(k) == b.get(k) for k in ("text", "sent_at"))


def closed(turn):
    """The turn as it is stored once it is over."""
    if not turn.get("in_progress"):
        return turn
    done = {"type": "done", "event_id": str(uuid.uuid4()), "event_datetime": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())}
    return {**turn, "in_progress": False, "events": [*turn["events"], done]}


def append(path, turns, folder):
    text = "".join(json.dumps(t, ensure_ascii=False) + "\n" for t in turns).encode()
    with open(path, "a+b") as f:
        if f.seek(0, os.SEEK_END):
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                text = b"\n" + text  # a line cut short by a kill stays alone
        f.write(text)
    own(path, folder)
    sync(path)
    sync(folder)
    if read_lines(path)[0][-len(turns):] != turns:
        raise OSError(f"{path} reads back differently")


def save(path, meta, folder):
    part = path + ".part"
    with open(part, "w", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
        json.dump(meta, f, ensure_ascii=False)
    os.chmod(part, os.stat(path).st_mode & 0o777)
    own(part, folder)
    sync(part)
    for written in (part, path):
        if written == path:
            os.replace(part, path)
            sync(folder)
        with open(written, encoding="utf-8") as f:
            if json.load(f) != meta:
                raise OSError(f"{written} reads back differently")


def stamp(path):
    return os.stat(path).st_size, os.stat(path).st_mtime_ns


def check_still(running, seen, state):
    if stamp(running) != seen:
        raise Refused(f"{running} changed meanwhile, the agent still runs: stop the agent first, then run this again. {state}")


def go_back(running, write, seen):
    folder, chat = os.path.dirname(running), running[:-len(RUNNING)]
    path, history = chat + ".json", chat + ".history.jsonl"
    aside = running + time.strftime(".moved-back-%Y%m%d-%H%M%S")
    if os.path.lexists(aside):
        raise Refused(f"{aside} exists already: run this again")
    turns, broken = read_turns(running)
    said = [f"{broken} line(s) cut short left out"] if broken else []
    if not os.path.exists(path):
        if os.path.exists(history):
            raise Refused(f"{path} is missing beside its history: put it back and run this again")
        said.append("the chat was deleted")
    else:
        try:
            with open(path, encoding="utf-8") as f:
                meta = json.load(f)
            done, current, waiting = int(meta.get("done_count") or 0), meta.get("current"), list(meta.get("waiting") or [])
            kept = {line["seq"]: line for line in read_lines(history)[0]} if os.path.exists(history) else {}
            done = max([done, *(seq + 1 for seq in kept)])
            if current is not None and current["seq"] < done:
                current = None  # in the history already
            if current is not None:
                kept[current["seq"]] = current
            left = [m["id"] for m in waiting]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
            raise Refused(f"{path} or its history can't be read ({e!r}): repair it or move the chat's files away and "
                          "run this again") from e
        cut, taken = [], set()
        for seq, (turn, took) in turns.items():
            if seq in kept and not same(kept[seq], turn):
                said.append(f"an older version ran another turn {seq} since: the cut one is only in the renamed file")
                continue
            taken |= took
            if seq < done:
                said.append(f"turn {seq} is in the history already")
            elif current is None:
                cut.append(turn)
                said.append(f"turn {seq} back, {len(turn['events'])} events")
            elif seq == current["seq"]:
                if len(turn["events"]) >= len(current["events"]):
                    current = turn  # a run stopped before the rename: the agent may have gone on
                said.append(f"turn {seq} is back already")
            else:
                raise Refused(f"{path} has a running turn {current['seq']} and {running} another one, {seq}: move one "
                              "away and run this again")
        new = {**meta, "current": cut[-1] if cut else current}
        if taken.intersection(left):
            new["waiting"] = [m for m in waiting if m["id"] not in taken]
            said.append("the waiting messages it was made of no longer wait")
        if len(cut) > 1:  # "current" holds one turn: those before it are over
            said.append(f"turn(s) {', '.join(str(t['seq']) for t in cut[:-1])} to the history, as cut")
            new["done_count"] = cut[-1]["seq"]
        if write:
            check_still(running, seen, "This chat was not changed")
            if cut[:-1]:
                append(history, [closed(t) for t in cut[:-1]], folder)
            if new != meta:
                save(path, new, folder)
    if write:
        check_still(running, seen, "The turn is in the settings already as it was read, the file is not renamed: "
                    "start no version before the second run, it brings the rest")
        os.rename(running, aside)
        sync(folder)
    return f"{'; '.join(said) or 'no turn in it'}; {os.path.basename(running)} renamed to {os.path.basename(aside)}"


def main():
    args = [a for a in sys.argv[1:] if a != "--write"]
    if len(args) != 1 or args[0].startswith("-"):
        sys.exit(__doc__)
    write, base = "--write" in sys.argv, os.path.abspath(args[0])
    folders = [base] if os.path.basename(base) == "agent_sessions" else sorted(
        glob.glob(os.path.join(glob.escape(base), "*", "agent_sessions")))
    if not folders or not os.path.isdir(base):
        sys.exit(f"NOTHING FOUND in {base}: no <project>/agent_sessions folder. Is it the right folder or volume? "
                 "Nothing changed.")
    files = [p for folder in folders for p in sorted(glob.glob(os.path.join(glob.escape(folder), "*" + RUNNING)))]
    if not files:
        print(f"Nothing to do: no cut turn in {len(folders)} folder(s).")
        return
    print("Stop the agent first: one that runs but writes nothing just now is not noticed.")
    seen = {path: stamp(path) for path in files}
    for writing in ([False, True] if write else [False]):  # look at every chat before the first write
        lines, refused = [], False
        for path in files:
            try:
                lines.append(f"{path}: {'' if writing else 'would do: '}{go_back(path, writing, seen[path])}")
            except (Refused, OSError) as e:
                refused = True
                lines.append(f"{path}: NOT CHANGED BACK: {e}")
        if refused:
            break
    print("\n".join(lines))
    if refused and not writing:
        print("Nothing was changed, in no chat.")
    sys.exit(1 if refused else 0)


if __name__ == "__main__":
    main()
