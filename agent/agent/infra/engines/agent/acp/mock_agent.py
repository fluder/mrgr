"""
Scripted mock agent: an ACP agent over stdio that plays back a fixed script instead of asking a model.

For UI tests: every run streams the same items at the same speed and costs no tokens. It is launched
like any registry agent (harness ``acp-mock``, see registry.py), only when the ``MRGR_MOCK_AGENT``
setting is on. Imports nothing but the stdlib and the ACP library, so it runs as a plain file:

    python3 -I mock_agent.py

The prompt picks the script: ``script: <name>`` plays a built-in script (mock_scripts/<name>.json),
``script: {...}`` / ``script: [...]`` plays inline JSON; any other prompt plays ``reply``.

A script is a list of steps (or ``{"steps": [...]}``); each step is one of:

    {"text": "...", "lines": 40, "rate": 5}      agent text; `lines` repeats the text as numbered lines
                                                 (default line if no text), `rate` = lines per second.
                                                 Each text step ends as its own timeline item.
    {"thought": "...", "lines": n, "rate": r}    thinking (the client may not show it)
    {"tool": "title", "kind": "execute", "input": {...}, "output": "...", "output_lines": 200,
     "rate": 20, "duration": 3, "status": "completed" | "failed", "diff": {"path", "old", "new"}}
                                                 a tool call: started, its output grows at `rate`
                                                 lines/s (or it waits `duration` s), then finishes
    {"pause": 2}                                 wait (seconds)
    {"usage": [used, size]}                      report the context size (also reported after each step)
    {"repeat": 100, "steps": [...]}              the steps N times; "{n}" = the round (1..N)
    {"end": "end_turn" | "refusal" | "max_tokens"}   stop the turn here

Strings may contain "{prompt}" (the prompt text without the script part). Stop (session/cancel) ends the
turn between chunks with stop reason "cancelled"; a running tool call is closed as failed.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from typing import Any

import acp
from acp import schema as s

SCRIPTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mock_scripts")
DEFAULT_SCRIPT = "reply"
CONTEXT_SIZE = 200_000
_UPDATE_INTERVAL = 0.1  # s between live updates of a growing tool output
_USAGE_INTERVAL = 0.25  # s between context reports
_LINE = "Line {i} of {count}: the quick brown fox jumps over the lazy dog."
_MARKER = re.compile(r"script:\s*", re.IGNORECASE)
_STOP_REASONS = ("end_turn", "max_tokens", "max_turn_requests", "refusal")


class Stopped(Exception):
    """The turn was cancelled."""


def builtin_names() -> list[str]:
    try:
        return sorted(f[:-5] for f in os.listdir(SCRIPTS_DIR) if f.endswith(".json"))
    except OSError:
        return []


def parse_prompt(text: str) -> tuple[list, str]:
    """(steps, prompt text without the script part) for a prompt."""
    m = _MARKER.search(text)
    if not m:
        return load_builtin(DEFAULT_SCRIPT), text.strip()
    rest = text[m.end():]
    other = text[:m.start()].strip()
    if rest[:1] in ("{", "["):
        try:
            value, end = json.JSONDecoder().raw_decode(rest)
        except ValueError as e:
            return [{"text": f"Mock agent: the inline script is not valid JSON ({e})."}], other
        return normalize(value), (other + " " + rest[end:].strip()).strip()
    name_m = re.match(r"[\w.-]+", rest)
    name = name_m.group(0) if name_m else ""
    other = (other + " " + rest[len(name):].strip()).strip()
    if name not in builtin_names():
        return [{"text": f"Mock agent: no script named {name!r}. Built-in scripts: {', '.join(builtin_names())}."}], other
    return load_builtin(name), other


def load_builtin(name: str) -> list:
    with open(os.path.join(SCRIPTS_DIR, f"{name}.json"), encoding="utf-8") as f:
        return normalize(json.load(f))


def normalize(value: Any) -> list:
    if isinstance(value, dict):
        return list(value["steps"]) if isinstance(value.get("steps"), list) else [value]
    if isinstance(value, list):
        return value
    return [{"text": str(value)}]


def _sub(value: Any, marks: dict[str, str]) -> Any:
    if isinstance(value, str):
        for key, repl in marks.items():
            value = value.replace(key, repl)
        return value
    if isinstance(value, list):
        return [_sub(v, marks) for v in value]
    if isinstance(value, dict):
        return {k: _sub(v, marks) for k, v in value.items()}
    return value


def _lines(step: dict, key: str) -> list[str]:
    """The step's chunks: its text as one chunk, or `lines` numbered lines (each ending in a newline)."""
    text = step.get(key)
    count = step.get("lines")
    if not count:
        return [str(text or "")]
    template = str(text) if text else _LINE
    return [template.replace("{i}", str(i)).replace("{count}", str(count)) + "\n" for i in range(1, int(count) + 1)]


class Turn:
    def __init__(self, agent: "MockAgent", session_id: str, prompt: str) -> None:
        self.agent, self.session_id, self.prompt = agent, session_id, prompt
        self.stopped = asyncio.Event()
        self.steers: list[str] = []
        self.last_usage = 0.0

    async def send(self, update: Any) -> None:
        await self.agent.conn.session_update(session_id=self.session_id, update=update)

    async def wait(self, seconds: float) -> None:
        if self.stopped.is_set():
            raise Stopped
        if seconds <= 0:
            await asyncio.sleep(0)
            return
        try:
            await asyncio.wait_for(self.stopped.wait(), timeout=seconds)
        except asyncio.TimeoutError:
            return
        raise Stopped

    async def usage(self, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self.last_usage >= _USAGE_INTERVAL:
            self.last_usage = now
            used = min(self.agent.context[self.session_id], CONTEXT_SIZE)
            await self.send(s.UsageUpdate(session_update="usage_update", used=used, size=CONTEXT_SIZE))

    def grow(self, chars: int) -> None:
        self.agent.context[self.session_id] += max(1, chars // 4)

    async def flush_text(self) -> None:
        # A non-text update ends the client's current text item, so each text step is its own item.
        await self.send(s.AgentPlanUpdate(session_update="plan", entries=[]))

    async def run(self, steps: list) -> str:
        """Plays the steps; returns the stop reason."""
        self.grow(len(self.prompt))
        await self.usage(force=True)
        try:
            reason = await self.play(steps, {"{prompt}": self.prompt})
        except Stopped:
            return "cancelled"
        await self.usage(force=True)
        return reason

    async def play(self, steps: list, marks: dict[str, str]) -> str:
        for raw in steps:
            await self.take_steers()
            step = _sub(raw, marks) if isinstance(raw, dict) else {"text": str(raw)}
            if "repeat" in step:
                for n in range(1, int(step["repeat"]) + 1):
                    reason = await self.play(list(raw.get("steps") or []), {**marks, "{n}": str(n)})
                    if reason != "end_turn":
                        return reason
            elif "text" in step or ("lines" in step and "thought" not in step):
                await self.stream(step, "text")
            elif "thought" in step:
                await self.stream(step, "thought")
            elif "tool" in step:
                await self.tool(step)
            elif "pause" in step:
                await self.wait(float(step["pause"]))
            elif "usage" in step:
                used, size = step["usage"]
                await self.send(s.UsageUpdate(session_update="usage_update", used=int(used), size=int(size)))
            elif "end" in step:
                reason = str(step["end"])
                return reason if reason in _STOP_REASONS else "end_turn"
            await self.usage()
        await self.take_steers()
        return "end_turn"

    async def stream(self, step: dict, key: str) -> None:
        rate = float(step.get("rate") or 0)
        for chunk in _lines(step, key):
            if key == "text":
                await self.send(acp.update_agent_message_text(chunk))
            else:
                await self.send(acp.update_agent_thought_text(chunk))
            self.grow(len(chunk))
            await self.wait(1 / rate if rate else 0)
        if key == "text":
            await self.flush_text()

    async def tool(self, step: dict) -> None:
        tool_id = f"mock-{uuid.uuid4().hex[:12]}"
        kind = step.get("kind") or "execute"
        title = str(step.get("tool") or "tool")
        raw_input = step.get("input")
        if raw_input is None and kind == "execute":
            raw_input = {"command": title}
        diff = step.get("diff")
        locations = [s.ToolCallLocation(path=diff["path"])] if isinstance(diff, dict) and diff.get("path") else None
        await self.send(acp.start_tool_call(tool_id, title, kind=kind, status="in_progress",
                                            raw_input=raw_input, locations=locations))
        lines = []
        if step.get("output"):
            lines.append(str(step["output"]))
        count = int(step.get("output_lines") or 0)
        template = str(step.get("output_line") or _LINE)
        lines += [template.replace("{i}", str(i)).replace("{count}", str(count)) for i in range(1, count + 1)]
        rate = float(step.get("rate") or 0)
        status = "failed" if step.get("status") == "failed" else "completed"
        shown = 0
        try:
            if rate and lines:
                last = time.monotonic()
                for i in range(1, len(lines) + 1):
                    await self.wait(1 / rate)
                    if time.monotonic() - last >= _UPDATE_INTERVAL or i == len(lines):
                        await self.send(self._output(tool_id, lines[:i]))
                        shown, last = i, time.monotonic()
            else:
                await self.wait(float(step.get("duration") or 0))
        except Stopped:
            await self.send(acp.update_tool_call(tool_id, status="failed", content=[acp.tool_content(
                acp.text_block("\n".join(lines[:shown] + ["(stopped)"])))]))
            raise
        content = [acp.tool_content(acp.text_block("\n".join(lines)))] if lines else []
        if isinstance(diff, dict) and diff.get("path"):
            content.append(acp.tool_diff_content(diff["path"], str(diff.get("new") or ""), diff.get("old")))
        await self.send(acp.update_tool_call(tool_id, status=status, content=content or None,
                                             raw_output=None if content else ""))
        self.grow(sum(len(line) + 1 for line in lines))

    async def take_steers(self) -> None:
        while self.steers:
            text = self.steers.pop(0)
            await self.send(acp.update_agent_message_text(f"Mock agent: got your message while working: {text}"))
            await self.flush_text()

    @staticmethod
    def _output(tool_id: str, lines: list[str]) -> Any:
        return acp.update_tool_call(tool_id, status="in_progress", content=[acp.tool_content(acp.text_block("\n".join(lines)))])


class MockAgent:
    def __init__(self) -> None:
        self.conn: Any = None
        self.context: dict[str, int] = {}
        self.turns: dict[str, Turn] = {}

    def on_connect(self, conn: Any) -> None:
        self.conn = conn

    async def initialize(self, protocol_version: int, **kwargs: Any) -> s.InitializeResponse:
        return s.InitializeResponse(
            protocol_version=protocol_version,
            agent_capabilities=s.AgentCapabilities(load_session=False),
            agent_info=s.Implementation(name="mock-agent", version="1"),
            field_meta={"steering": {"supported": True}},
        )

    async def authenticate(self, method_id: str, **kwargs: Any) -> s.AuthenticateResponse:
        return s.AuthenticateResponse()

    async def new_session(self, cwd: str, **kwargs: Any) -> s.NewSessionResponse:
        session_id = uuid.uuid4().hex
        self.context[session_id] = 0
        model = s.SessionConfigOptionSelect(
            type="select", id="model", name="Model", category="model", current_value="mock",
            options=[s.SessionConfigSelectOption(value="mock", name="Mock (scripted)")])
        return s.NewSessionResponse(session_id=session_id, config_options=[model])

    async def set_config_option(self, config_id: str, session_id: str, value: Any, **kwargs: Any) -> None:
        return None

    async def set_session_mode(self, session_id: str, mode_id: str, **kwargs: Any) -> None:
        return None

    async def prompt(self, session_id: str, prompt: list, **kwargs: Any) -> s.PromptResponse:
        text = "".join(getattr(b, "text", "") or "" for b in prompt)
        steps, rest = parse_prompt(text)
        self.context.setdefault(session_id, 0)
        turn = self.turns[session_id] = Turn(self, session_id, rest)
        try:
            reason = await turn.run(steps)
        finally:
            if self.turns.get(session_id) is turn:
                del self.turns[session_id]
        return s.PromptResponse(stop_reason=reason)

    async def cancel(self, session_id: str, **kwargs: Any) -> None:
        turn = self.turns.get(session_id)
        if turn:
            turn.stopped.set()

    async def ext_method(self, method: str, params: dict) -> dict:
        if method.lstrip("_") == "session/steering":
            turn = self.turns.get(str(params.get("sessionId")))
            if turn is None or turn.stopped.is_set():
                return {"outcome": "idle"}
            text = "".join(b.get("text", "") for b in params.get("prompt") or [] if isinstance(b, dict))
            turn.steers.append(text)
            return {"outcome": "injected"}
        raise acp.RequestError.method_not_found(method)

    async def ext_notification(self, method: str, params: dict) -> None:
        return None


def main() -> None:
    asyncio.run(acp.run_agent(MockAgent()))


if __name__ == "__main__":
    main()
