"""`mrgr terminal ...` — terminal sessions of the agent session's project."""

import sys
import time

from .client import DEPLOYMENT, TERMINALS, call, rpc
from .output import col, hr


def cmd_terminal_list() -> None:
    terminals = rpc(TERMINALS)
    if not terminals:
        print("no terminal sessions")
        return
    print(f"terminal sessions ({len(terminals)}):")
    print(f"  {'ID':<36}  {'OWNER':<12}  {'NAME':<40}  STATUS")
    print(f"  {'─'*36}  {'─'*12}  {'─'*40}  ──────")
    for t in terminals.values():
        status = "alive" if t.get("is_alive") else "ended"
        print(f"  {col(t['id'], 36)}  {col(t.get('owner') or 'user', 12)}  {col(t.get('name') or '(none)', 40)}  {status}")


def cmd_terminal_content(terminal_id: str, limit: int, offset: int) -> None:
    text = rpc(TERMINALS, terminal_id, call("get_scrollback_text"))
    lines = [ln.rstrip("\r") for ln in text.split("\n")]
    while lines and not lines[-1].strip():
        lines.pop()
    end = max(0, len(lines) - max(0, offset))
    page = lines[max(0, end - max(1, limit)):end]
    print("\n".join(page))
    print(hr(), file=sys.stderr)
    print(f"showing {len(page)} of {len(lines)} lines" + (f"  (offset={offset})" if offset else ""), file=sys.stderr)


def cmd_terminal_send(terminal_id: str, keys: str) -> None:
    rpc(TERMINALS, terminal_id, call("send_keys", keys))
    display = repr(keys) if len(keys) < 60 else repr(keys[:57]) + "…"
    print(f"sent {display} to {terminal_id}")


def cmd_terminal_close(terminal_id: str) -> None:
    rpc(DEPLOYMENT, call("destroy_terminal_session", terminal_id))
    print(f"closed terminal {terminal_id}")


_PROMPT_ENDS = ("$", "#", ">", "%")


def _scrollback(terminal_id: str) -> str:
    return rpc(TERMINALS, terminal_id, call("get_scrollback_text"))


def cmd_terminal_run(terminal_id: str, command: str, timeout: float) -> None:
    """Type the command, press Enter once, wait until a prompt is back and the output is quiet
    (or the timeout), print the output that appeared after the command."""
    command = command.rstrip("\r\n")
    if not command.strip():
        raise SystemExit("error: empty command")
    before = _scrollback(terminal_id)
    rpc(TERMINALS, terminal_id, call("send_keys", command + "\r"))
    start = last_change = time.monotonic()
    text, finished, alive = before, False, True
    while time.monotonic() - start < timeout:
        time.sleep(0.3)
        now = _scrollback(terminal_id)
        if now != text:
            text, last_change = now, time.monotonic()
            continue
        if not alive:  # it ended, and the text read since is the last
            break
        alive = rpc(TERMINALS, terminal_id, "is_alive")
        new = _new_output(before, text, command)
        tail = new[-1].rstrip() if new else ""
        # Done: something came after the command line, the last line is a shell prompt again
        # (its path may differ after a cd), and nothing changed for a moment.
        if (len(new) > 1 and tail.endswith(_PROMPT_ENDS) and command.split("\n")[-1].strip() not in tail
                and time.monotonic() - last_change >= 0.6):
            finished = True
            break
    new = _new_output(before, text, command)
    body = new[1:-1] if finished else new[1:]  # without the echoed command line and the new prompt
    print("\n".join(line.strip("\r") for line in body).strip("\n"))
    if not alive:
        print("(the terminal has ended: open a new one to go on)", file=sys.stderr)
    elif not finished:
        print(f"(no prompt back after {timeout:g}s: the command may still run; "
              f"read more with 'mrgr terminal content {terminal_id}')", file=sys.stderr)


def _new_output(before: str, after: str, command: str) -> list[str]:
    """Lines from the echoed command line on."""
    if after.startswith(before):
        start = before.rfind("\n") + 1  # the prompt line the command was typed on
    else:  # scrollback was trimmed: find the echoed command instead
        first = command.split("\n")[0]
        start = after.rfind(first)
        start = after.rfind("\n", 0, start) + 1 if start >= 0 else max(0, len(after) - 20000)
    return after[start:].split("\n")
