import asyncio
import json
import time
from typing import Awaitable, Callable

from agent.infra.browser.cdp_session import CDPSession

from agent.log import browser as logger

_MAX_BODY_CHARS = 50_000
_BODY_CONCURRENCY = 4

OnEventT = Callable[[str, dict], Awaitable[None]]


def _remote_obj_str(obj: dict) -> str:
    t = obj.get("type", "")
    if t == "string":
        return obj.get("value", "")
    if t in ("number", "boolean"):
        return str(obj.get("value", ""))
    if t == "undefined":
        return "undefined"
    if t == "object" and obj.get("subtype") == "null":
        return "null"
    return obj.get("description", str(obj.get("value", "")))


def _format_args(args: list) -> str:
    return " ".join(_remote_obj_str(a) for a in args)


def _format_stack(stack: dict | None, max_frames: int = 3) -> str:
    if not stack:
        return ""
    lines = []
    for f in stack.get("callFrames", [])[:max_frames]:
        fn = f.get("functionName") or "<anonymous>"
        url = f.get("url", "")
        ln = f.get("lineNumber", 0) + 1
        lines.append(f"  at {fn} ({url}:{ln})")
    return "\n".join(lines)


class CDPMonitor:
    """
    Subscribes to a CDPSession to capture network and console events, forwarding
    them via on_event(event_type, data).  On every connect/reconnect it
    re-enables the Network and Runtime domains automatically.
    """

    def __init__(self, cdp_session: CDPSession, on_event: OnEventT) -> None:
        self._session = cdp_session
        self._on_event = on_event
        self._body_sem = asyncio.Semaphore(_BODY_CONCURRENCY)

    def start(self) -> None:
        self._session.subscribe(self._on_cdp_event)

    async def stop(self) -> None:
        self._session.unsubscribe(self._on_cdp_event)

    async def execute_js(self, expression: str) -> dict:
        """Execute JS in the page; return {result: str|None, error: str|None}."""
        if not self._session.connected:
            return {"result": None, "error": "not connected"}
        try:
            resp = await self._session.send_cmd("Runtime.evaluate", {
                "expression": expression,
                "returnByValue": True,
                "awaitPromise": True,
                "userGesture": True,
            })
            if "exceptionDetails" in resp:
                d = resp["exceptionDetails"]
                msg = d.get("text") or _remote_obj_str(d.get("exception", {}))
                return {"result": None, "error": msg}
            result = resp.get("result", {})
            if result.get("type") == "object" and "value" in result:
                # returnByValue gives objects/arrays as plain JSON values: print them as JSON
                return {"result": json.dumps(result["value"], ensure_ascii=False), "error": None}
            return {"result": _remote_obj_str(result), "error": None}
        except Exception as exc:
            return {"result": None, "error": str(exc)}

    # ── CDPSession subscriber ─────────────────────────────────────────────────

    async def _on_cdp_event(self, method: str, params: dict) -> None:
        if method == "__connected__":
            await self._enable_domains()
        elif method.startswith("Network.") or method.startswith("Runtime.") or method.startswith("Page."):
            try:
                await self._do_process(method, params)
            except Exception as exc:
                logger.debug("cdp_monitor: process %s error: %s", method, exc)

    async def _enable_domains(self) -> None:
        try:
            await self._session.send_cmd("Network.enable", {"maxPostDataSize": 65536})
            await self._session.send_cmd("Runtime.enable")
            await self._session.send_cmd("Page.enable")
            logger.debug("cdp_monitor: domains enabled")
        except Exception as exc:
            logger.debug("cdp_monitor: enable domains failed: %s", exc)

    # ── event processing ──────────────────────────────────────────────────────

    async def _do_process(self, method: str, params: dict) -> None:
        if method == "Network.requestWillBeSent":
            req = params.get("request", {})
            await self._on_event("network_request", {
                "request_id": params.get("requestId", ""),
                "url": req.get("url", ""),
                "method": req.get("method", "GET"),
                "headers": {str(k): str(v) for k, v in req.get("headers", {}).items()},
                "post_data": req.get("postData"),
                "resource_type": params.get("type", "Other"),
                "timestamp": params.get("wallTime", time.time()),
            })

        elif method == "Network.responseReceived":
            resp = params.get("response", {})
            await self._on_event("network_response", {
                "request_id": params.get("requestId", ""),
                "status": resp.get("status", 0),
                "status_text": resp.get("statusText", ""),
                "headers": {str(k): str(v) for k, v in resp.get("headers", {}).items()},
                "mime_type": resp.get("mimeType", ""),
                "timestamp": params.get("timestamp", time.time()),
            })

        elif method == "Network.loadingFinished":
            rid = params.get("requestId", "")
            body = await self._fetch_body(rid)
            if body:
                await self._on_event("network_body", {"request_id": rid, **body})

        elif method == "Network.loadingFailed":
            await self._on_event("network_failed", {
                "request_id": params.get("requestId", ""),
                "error_text": params.get("errorText", "Failed"),
                "timestamp": params.get("timestamp", time.time()),
            })

        elif method == "Network.eventSourceMessageReceived":
            # SSE connections never fire loadingFinished, so individual messages
            # must be captured here rather than via getResponseBody.
            await self._on_event("sse_message", {
                "request_id": params.get("requestId", ""),
                "event_id": params.get("eventId", ""),
                "event_name": params.get("eventName", "") or "message",
                "data": params.get("data", ""),
                "timestamp": params.get("timestamp", time.time()),
            })

        elif method == "Runtime.consoleAPICalled":
            _level_map = {"warning": "warn", "assert": "error"}
            raw = params.get("type", "log")
            level = _level_map.get(raw, raw)
            await self._on_event("console_entry", {
                "level": level,
                "text": _format_args(params.get("args", [])),
                "timestamp": params.get("timestamp", time.time()),
            })

        elif method == "Page.frameNavigated":
            frame = params.get("frame", {})
            if "parentId" not in frame:  # main frame only
                url = frame.get("url", "")
                if url and not url.startswith("chrome") and not url.startswith("devtools://"):
                    await self._on_event("url_changed", {"url": url})

        elif method == "Page.navigatedWithinDocument":
            url = params.get("url", "")
            if url and not url.startswith("chrome") and not url.startswith("devtools://"):
                await self._on_event("url_changed", {"url": url})

        elif method == "Runtime.exceptionThrown":
            d = params.get("exceptionDetails", {})
            text = d.get("text", "Uncaught")
            exc_obj = d.get("exception", {})
            if exc_obj:
                desc = _remote_obj_str(exc_obj)
                if desc and desc != text:
                    text = f"{text}: {desc}"
            stack = _format_stack(d.get("stackTrace"))
            if stack:
                text = f"{text}\n{stack}"
            await self._on_event("console_entry", {
                "level": "exception",
                "text": text,
                "timestamp": params.get("timestamp", time.time()),
            })

    async def _fetch_body(self, request_id: str) -> dict | None:
        if not request_id or not self._session.connected:
            return None
        try:
            async with self._body_sem:
                resp = await self._session.send_cmd(
                    "Network.getResponseBody", {"requestId": request_id}
                )
            body: str = resp.get("body", "")
            b64: bool = resp.get("base64Encoded", False)
            truncated = len(body) > _MAX_BODY_CHARS
            if truncated:
                body = body[:_MAX_BODY_CHARS]
            return {"body": body, "base64_encoded": b64, "truncated": truncated}
        except Exception:
            return None
