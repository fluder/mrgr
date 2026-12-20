"""`mrgr browser network ...` — the browser session's buffered network log."""

import sys

from .client import BROWSERS, call, rpc
from .output import hr


def _network_fetch(browser_id: str, limit: int, filter_text: str) -> tuple[list[dict], int]:
    entries = rpc(BROWSERS, browser_id, call("get_network_log"))
    total = len(entries)
    needle = filter_text.lower()
    if needle:
        entries = [
            e for e in entries
            if any(needle in str(e.get(k, "")).lower() for k in ("url", "event_name", "data", "error_text"))
        ]
    return entries[-max(1, limit):], total


def _network_print_grouped(entries: list[dict]) -> int:
    """Print entries grouped by request_id. Returns number of requests shown."""
    reqs: dict[str, dict] = {}
    order: list[str] = []
    for entry in entries:
        t = entry.get("type")
        rid = entry.get("request_id", "")
        if t == "network_request":
            reqs[rid] = dict(entry)
            order.append(rid)
        elif t == "network_response":
            if rid in reqs:
                reqs[rid]["_response"] = entry
        elif t == "network_body":
            if rid in reqs:
                reqs[rid]["_body"] = entry
        elif t == "network_failed":
            if rid in reqs:
                reqs[rid]["_failed"] = entry
            else:
                reqs.setdefault(rid, {"url": "(unknown)", "method": "?", "_failed": entry})
                if rid not in order:
                    order.append(rid)
        elif t == "sse_message":
            if rid not in reqs:
                reqs[rid] = {"url": "(sse)", "method": "GET"}
                order.append(rid)
            reqs[rid].setdefault("_sse", []).append(entry)

    seen: set[str] = set()
    for rid in order:
        if rid in seen:
            continue
        seen.add(rid)
        req = reqs[rid]
        url = req.get("url", "(unknown)")
        method = req.get("method", "GET")
        rtype = req.get("resource_type", "")
        resp = req.get("_response")
        body = req.get("_body")
        failed = req.get("_failed")
        sse_events = req.get("_sse", [])

        type_tag = f"  [{rtype}]" if rtype and rtype not in ("Other", "Document") else ""
        print(f"{method} {url}{type_tag}")
        if resp:
            status = resp.get("status", "")
            mime = resp.get("mime_type", "")
            print(f"  {status}  ({mime})")
        if failed:
            print(f"  ERROR: {failed.get('error_text', 'failed')}")
        if body:
            raw = body.get("body", "")
            b64 = body.get("base64_encoded", False)
            truncated = body.get("truncated", False)
            if b64:
                print(f"  Body: {len(raw)} bytes base64{' (truncated)' if truncated else ''}")
            else:
                preview = raw[:300].replace("\n", "↵")
                print(f"  Body: {preview}{'…' if len(raw) > 300 or truncated else ''}")
        for msg in sse_events:
            name = msg.get("event_name", "message")
            eid = msg.get("event_id", "")
            data = msg.get("data", "")
            id_part = f"  id={eid}" if eid else ""
            data_preview = data[:200].replace("\n", "↵") + ("…" if len(data) > 200 else "")
            print(f"  SSE [{name}]{id_part}  {data_preview}")
        print()
    return len(seen)


def _network_print_sse(entries: list[dict]) -> int:
    """Print a status summary of SSE connections. Returns number of connections shown."""
    import datetime

    conns: dict[str, dict] = {}
    order: list[str] = []

    for entry in entries:
        t = entry.get("type")
        rid = entry.get("request_id", "")
        if t == "network_request":
            conns[rid] = {"url": entry.get("url", ""), "status": "pending", "messages": [], "last_ts": 0}
            order.append(rid)
        elif t == "network_response":
            if rid in conns:
                conns[rid]["status"] = f"open  (HTTP {entry.get('status', '')})"
        elif t == "network_failed":
            if rid in conns:
                conns[rid]["status"] = f"failed: {entry.get('error_text', 'unknown')}"
            else:
                conns[rid] = {"url": "(unknown)", "status": f"failed: {entry.get('error_text', 'unknown')}", "messages": [], "last_ts": 0}
                order.append(rid)
        elif t == "sse_message":
            if rid not in conns:
                conns[rid] = {"url": "(sse)", "status": "open", "messages": [], "last_ts": 0}
                order.append(rid)
            conns[rid]["messages"].append(entry)
            conns[rid]["last_ts"] = max(conns[rid]["last_ts"], entry.get("timestamp", 0))

    seen: set[str] = set()
    for rid in order:
        if rid in seen:
            continue
        seen.add(rid)
        c = conns[rid]
        msgs = c["messages"]
        msg_count = len(msgs)
        last_ts = c["last_ts"]
        last_str = (
            datetime.datetime.fromtimestamp(last_ts).strftime("%H:%M:%S")
            if last_ts else "—"
        )
        count_part = f"  {msg_count} message(s), last at {last_str}" if msg_count else ""
        print(f"SSE  {c['url']}")
        print(f"     status: {c['status']}{count_part}")
        if msgs:
            last = msgs[-1]
            name = last.get("event_name", "message")
            data = last.get("data", "")
            preview = data[:200].replace("\n", "↵") + ("…" if len(data) > 200 else "")
            print(f"     last [{name}]: {preview}")
        print()

    return len(seen)


def cmd_browser_network(browser_id: str, limit: int, filter_text: str, sse: bool, clear: bool) -> None:
    entries, total = _network_fetch(browser_id, limit, filter_text)
    if not entries:
        print(f"no network entries  (total in log: {total})")
    elif sse:
        sse_ids = {x.get("request_id") for x in entries if x.get("type") == "sse_message"}
        sse_entries = [
            e for e in entries
            if e.get("type") in ("network_request", "network_response", "network_failed", "sse_message")
            and (e.get("resource_type") == "EventSource" or e.get("type") == "sse_message" or e.get("request_id") in sse_ids)
        ]
        shown = _network_print_sse(sse_entries)
        print(f"{shown} SSE connection(s)  (total entries in log: {total})", file=sys.stderr)
    else:
        shown = _network_print_grouped(entries)
        print(hr(), file=sys.stderr)
        print(f"showing {shown} request(s)  (total entries in log: {total})", file=sys.stderr)
    if clear:
        rpc(BROWSERS, browser_id, call("clear_network_log"))
        print("log cleared", file=sys.stderr)
