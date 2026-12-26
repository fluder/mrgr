"""
ACP backend — drives any agent speaking the Agent Client Protocol over stdio.

One long-lived agent subprocess per engine; each ``run_prompt`` is a
``session/prompt`` turn whose ``session/update`` notifications are translated
into ``PromptEvent``s.
"""

import asyncio
import collections
import contextlib
import difflib
import os
import shlex
import time
from typing import Any, AsyncIterator

import acp
from acp import schema as s

import agent.settings as settings
from agent.infra.engines import jail as jail_engines
from agent.infra.jail.cgroup import JailCgroup
from agent.infra.jail.env import jail_env as filter_jail_env
from agent.infra.transport import cli_server
from agent.shared.interfaces.agent_engine import ContextUsageChanged, EngineCrashed, EngineEvent, EngineNotice, EngineOptions, IAgentEngine, OptionsChanged, SelfStartedTurn, ToolCallFinished
from agent.log import claude as logger

from .mrgr_allow import is_mrgr_command, refusal
from agent.shared.types import AgentOption, PromptEvent, PromptEventType


_READONLY_DENIED_KINDS = {"edit", "delete", "move"}
_STREAM_LIMIT = 10 * 1024 * 1024  # large tool results arrive as single JSON lines
_OUTPUT_LIMIT = 8000  # chars of tool output kept per event; it is persisted and streamed
_STDERR_TAIL = 20  # lines quoted in the crash report
_START_ERROR_LIMIT = 300  # chars of the stderr line quoted when the agent dies at the start
_MASK_MIN = 8  # env values shorter than this aren't masked in it: they'd garble the text
_SELF_TURN_QUIET = 5.0  # s without an update: a turn the agent started by itself is over
_SELF_TURN_TOOL_WAIT = 600.0  # s a tool call still open (a long command) keeps it open without updates
# ACP tool kind -> existing frontend widget, for agents that don't report Claude tool names.
_KIND_WIDGETS = {"read": "Read", "edit": "Edit", "execute": "Bash"}
_TOOL_DONE = ("completed", "failed")  # a tool call's final statuses


class AcpAgentEngine(IAgentEngine):
    """Also the ACP client object: the library calls session_update/request_permission on it."""

    def __init__(self, command: list[str], cwd: str, session_id: str | None = None, env: dict[str, str] | None = None,
                 hidden: list[str] | None = None, mrgr_only: bool = False, ask_first_mode: str | None = None,
                 resume_id: str | None = None, self_turns: bool = True) -> None:
        self.session_id = session_id
        # False (a team doer): the agent may not start a turn by itself. Such a turn is cancelled and its
        # updates dropped: no SelfStartedTurn, nothing shown, nothing left for the next prompt.
        self._self_turns = self_turns
        self._refused_last = float("-inf")  # loop time of the last dropped self-turn update
        # The ACP session to continue (session/resume) at the first spawn; None = a new session.
        # `resumed` says whether that worked (else a new session was started).
        self._resume_id = resume_id
        self.resumed = False
        # A team member's talker: every permission request but a plain mrgr command is refused,
        # and the session is put into the harness's ask-first mode (mrgr_allow.ASK_FIRST_MODES).
        self._mrgr_only = mrgr_only
        # Why its commands were refused, not told yet: the permission reply has no text, so the
        # agent is told by a steer once the tool batch has finished, else with the next prompt.
        self._refusals: list[str] = []
        self._telling: asyncio.Task | None = None  # the running steer of them (kept from GC)
        self._ask_first_mode = ask_first_mode
        self._hidden = list(hidden or [])  # paths in its home the jail doesn't show (team members' own memory)
        self.cwd = cwd
        self._command = command
        self._env = env or {}
        self._closed = False
        self._crashed = False  # process died; respawn before the next turn
        self._prompt_lock = asyncio.Lock()
        self._stack = contextlib.AsyncExitStack()
        self._conn: Any = None  # acp ClientSideConnection
        self._proc = None  # JailHandle (process-like)
        self._jail_engine = ""  # name of the engine that runs it
        self._exited: asyncio.Task | None = None  # resolves when the process exits
        self._cgroup: JailCgroup | None = None  # this process tree's cgroup (accounting, OOM notices)
        self._stderr_tail: collections.deque[str] = collections.deque(maxlen=_STDERR_TAIL)
        self._acp_session_id: str | None = None
        self._can_resume = False  # initialize: agentCapabilities.sessionCapabilities.resume
        # From `initialize`; kept even when `session/new` then fails, so callers can offer auth.
        self.auth_methods: list[Any] = []
        self._config_options: list[Any] = []
        self._applied: dict[str, str] = {}  # category -> value we last set
        self._initial: dict[str, str] = {}  # category -> agent's own default, to restore "Default"
        self._readonly = False
        self._turn_active = False
        # Context sizes (`used`) the agent reported during the running turn, and its size before the turn:
        # the turn's token estimate when the agent reports no usage of its own (turn_context_usage).
        self._turn_reports: list[int] = []
        self._turn_baseline = 0
        # The agent takes `_session/steering` (advertised in `initialize` `_meta.steering.supported`;
        # Claude's and Codex's adapters do): a message injected into the running turn.
        self._can_steer = False
        # `initialize` agentCapabilities.promptCapabilities.image: the agent takes image blocks.
        self.supports_images = False
        # Per-turn translation state.
        self._queue: asyncio.Queue[PromptEvent] | None = None
        self._text_buf: list[str] = []
        self._tools: dict[str, dict] = {}  # tool_call_id -> merged state + its emitted PromptEvent
        self._events: asyncio.Queue[EngineEvent | None] = asyncio.Queue()  # None = closed
        # A turn the agent started by itself (no session/prompt from us, e.g. Claude Code when a background
        # command finishes): its events go to _self_queue, read by self_turn_events(); it ends after
        # _SELF_TURN_QUIET s without updates (generic: ACP has no end signal for it).
        self._self_turn = False
        self._self_queue: asyncio.Queue[PromptEvent] | None = None
        self._self_consumed = False
        self._self_last = 0.0
        self._self_ended = asyncio.Event()
        self._self_ended.set()
        self._dropped_kinds: set[str] = set()  # update kinds already logged as dropped outside a turn

    async def start(self) -> None:
        await self._spawn()

    @property
    def acp_session_id(self) -> str | None:
        return self._acp_session_id

    @property
    def jail_id(self) -> str | None:
        """The jail the agent runs in, e.g. for the login browser's localhost (`none` engine: an id
        whose localhost is the pod's own)."""
        return getattr(self._proc, "jail_id", None)

    async def authenticate(self, method_id: str) -> None:
        """Run an ACP `authenticate` method on a fresh connection (before any session exists)."""
        if self._conn is None:
            await self._connect()
        await self._conn.authenticate(method_id=method_id)

    async def run_prompt(self, prompt: str, model: str | None = None, effort: str | None = None, extra_args: list[str] | None = None, readonly_mode: bool = False, images: list[tuple[str, str]] | None = None) -> AsyncIterator[PromptEvent]:
        if self._closed:
            raise RuntimeError(f"ACP session {self.session_id!r} is closed")
        async with self._prompt_lock:
            yield PromptEvent(type=PromptEventType.USER, content=prompt)
            if self._self_turn:
                # The agent is in a turn of its own: never a second one on top; ours follows it.
                logger.info("acp: prompt waits for the self-started turn to end")
                await self._self_ended.wait()
            if self._refusals:
                prompt = "\n".join(self._refusals) + "\n\n" + prompt
                self._refusals = []
            loop = asyncio.get_running_loop()
            while (quiet_in := self._refused_last + _SELF_TURN_QUIET - loop.time()) > 0:
                # A refused self-started turn still sends updates: they mustn't land in ours.
                logger.info("acp: prompt waits for the cancelled self-started turn to go quiet")
                await asyncio.sleep(quiet_in)
            if self._self_queue is not None and not self._self_consumed:
                # Nobody showed that turn (the prompt raced its announcement): its events go first here.
                self._self_consumed = True
                while not self._self_queue.empty():
                    ev = self._self_queue.get_nowait()
                    if ev.type != PromptEventType.DONE:
                        yield ev
            if self._crashed:
                await self._respawn()
            assert self._conn and self._acp_session_id and self._exited

            # Model first: it can change which efforts are valid.
            await self._apply_config("model", model)
            await self._apply_config("thought_level", effort)

            self._readonly = readonly_mode
            self._queue = queue = asyncio.Queue()
            self._text_buf, self._tools = [], {}
            self._turn_baseline, self._turn_reports = (self.context_usage or (0, 0))[0], []
            self._turn_active = True

            exited = self._exited
            stop_reason = ""
            usage: dict | None = None
            turn = asyncio.create_task(self._conn.prompt(session_id=self._acp_session_id, prompt=self._prompt_blocks(prompt, images)))
            try:
                while not (turn.done() and queue.empty()):
                    getter = asyncio.create_task(queue.get())
                    done, _ = await asyncio.wait({getter, turn, exited}, timeout=0.5, return_when=asyncio.FIRST_COMPLETED)
                    if getter in done:
                        yield getter.result()
                        continue
                    getter.cancel()
                    if exited in done:
                        break  # crash is reported via listen_events; end the turn with what we have
                    if not done:
                        yield PromptEvent(type=PromptEventType.PROGRESS)
                if not exited.done():
                    resp = turn.result()
                    stop_reason = str(getattr(resp.stop_reason, "value", resp.stop_reason) or "")
                    usage = _usage(getattr(resp, "usage", None))
                    logger.info("acp: turn finished (stop_reason=%s, usage=%s, context %s -> %s)",
                                resp.stop_reason, usage, self._turn_baseline, self._turn_reports)
            finally:
                if not turn.done():
                    if not exited.done():
                        # Consumer went away mid-turn: stop the agent too, not just our request.
                        await self.interrupt()
                    turn.cancel()
                await asyncio.gather(turn, return_exceptions=True)
                self._turn_active = False
            # Not in `finally`: yielding there would swallow a CancelledError.
            for ev in self._flush():
                yield ev
            self._queue = None
            done = PromptEvent(type=PromptEventType.DONE, stop_reason=stop_reason, usage=usage)
            context = None if usage else _context_turn(self._turn_baseline, self._turn_reports)
            self.turn_context_usage = (done.event_id, context) if context else None
            yield done

    async def request_permission(self, session_id: str, tool_call: s.ToolCallUpdate, options: list[s.PermissionOption], **kwargs: Any) -> s.RequestPermissionResponse:
        # Everything is pre-approved, except readonly mode refuses mutating tools; the mrgr CLI
        # is always allowed (it enforces its own rules).
        raw = tool_call.raw_input if isinstance(tool_call.raw_input, dict) else {}
        command = str(raw.get("command") or "")
        mrgr = is_mrgr_command(command)
        if self._mrgr_only:
            allow = mrgr
            if not allow:
                why = refusal(command) if command else f"only mrgr shell commands are available to you, not {tool_call.title}"
                logger.info("acp: talker %s: refused %s (%s): %s", self.session_id, tool_call.kind, tool_call.title, why)
                again = " Run it again in that form." if command else ""
                self._refusals.append(f"mrgr refused `{command[:80] or tool_call.title}`: {why}.{again}")
        else:
            allow = not (self._readonly and tool_call.kind in _READONLY_DENIED_KINDS) or mrgr
        wanted = ("allow_once", "allow_always") if allow else ("reject_once", "reject_always")
        for kind in wanted:
            for opt in options:
                if opt.kind == kind:
                    return s.RequestPermissionResponse(outcome=s.AllowedOutcome(outcome="selected", option_id=opt.option_id))
        return s.RequestPermissionResponse(outcome=s.DeniedOutcome(outcome="cancelled"))

    async def session_update(self, session_id: str, update: Any, **kwargs: Any) -> None:
        if isinstance(update, s.UsageUpdate):
            # Sent after each model request (in or outside a turn): `used` is the context size right now.
            if self._turn_active and not self._self_turn:
                self._turn_reports.append(update.used)
            self._set_context_usage((update.used, update.size))
            return
        if isinstance(update, s.ConfigOptionUpdate):
            # Can arrive outside a turn, e.g. the agent narrowing efforts after a model switch.
            self._set_config_options(update.config_options)
            return
        if isinstance(update, s.ToolCallProgress) and (t := self._tools.get(update.tool_call_id)) and t["event"]:
            # Results and post-tool hooks can land after the turn ends; keep refining the shown event.
            self._on_tool_update(update)
            return
        if not self._turn_active or self._queue is None:
            if not isinstance(update, (s.AgentMessageChunk, s.AgentThoughtChunk, s.ToolCallStart, s.ToolCallProgress)):
                self._log_dropped(update)  # e.g. post-turn mode / command / usage updates
                return
            if not self._self_turns:
                await self._refuse_self_turn()
                return
            self._begin_self_turn()  # the agent works with no prompt of ours
        if self._self_turn:
            self._self_last = asyncio.get_running_loop().time()
        is_text = isinstance(update, s.AgentMessageChunk)
        if not is_text and not isinstance(update, s.AgentThoughtChunk):
            # Text is buffered per message so the UI gets one block, not one per token.
            self._emit_text()

        if is_text:
            if isinstance(update.content, s.TextContentBlock):
                self._text_buf.append(update.content.text)
        elif isinstance(update, (s.ToolCallStart, s.ToolCallProgress)):
            self._on_tool_update(update)

    async def self_turn_events(self) -> AsyncIterator[PromptEvent]:
        queue = self._self_queue
        if queue is None or self._self_consumed:
            return
        self._self_consumed = True
        while True:
            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.5)
            except asyncio.TimeoutError:
                if self._self_queue is not queue and queue.empty() and not self._self_turn:
                    return  # replaced without an end (closed engine)
                yield PromptEvent(type=PromptEventType.PROGRESS)
                continue
            yield event
            if event.type == PromptEventType.DONE:
                return

    # ── config ────────────────────────────────────────────────────────────────

    async def options(self) -> EngineOptions:
        return self._options()

    async def listen_events(self) -> AsyncIterator[EngineEvent]:
        while (event := await self._events.get()) is not None:
            yield event

    async def interrupt(self) -> None:
        if self._turn_active and self._conn and self._acp_session_id:
            # Agent answers the pending session/prompt with stop_reason=cancelled.
            try:
                await self._conn.cancel(session_id=self._acp_session_id)
                logger.info("acp: sent session/cancel")
            except Exception:
                logger.warning("acp: session/cancel failed", exc_info=True)

    async def steer(self, text: str) -> bool:
        if not (self._can_steer and self._turn_active and self._conn and self._acp_session_id):
            return False
        try:
            # `promptRequired`: with no turn running the agent hands the text back instead of
            # starting a turn of its own; the caller then delivers it as usual.
            resp = await self._conn.ext_method("session/steering", {
                "sessionId": self._acp_session_id,
                "prompt": [{"type": "text", "text": text}],
                "_meta": {"steering": {"idleBehavior": "promptRequired"}},
            })
        except Exception:
            logger.warning("acp: session/steering failed", exc_info=True)
            return False
        outcome = (resp or {}).get("outcome") if isinstance(resp, dict) else None
        logger.info("acp: steered (outcome=%s)", outcome)
        if outcome != "injected":
            return False
        if self._queue is not None:
            # Shown in the turn's timeline where it went in: after the text streamed so far.
            self._emit_text()
            self._queue.put_nowait(PromptEvent(type=PromptEventType.USER, content=text, source="steer"))
        return True

    async def _tell_refusals(self) -> None:
        notes, self._refusals = self._refusals, []
        if notes and not await self.steer("\n".join(notes)):
            self._refusals = notes + self._refusals  # goes with the next prompt

    async def close(self) -> None:
        self._closed = True
        self._end_self_turn()
        await self._stack.aclose()
        self._events.put_nowait(None)
        logger.info("acp: session closed")

    async def _spawn(self) -> None:
        await self._connect()
        resume_id, self._resume_id = self._resume_id, None
        self.resumed = False
        resp = None
        if resume_id and self._can_resume:
            try:
                resp = await self._conn.resume_session(session_id=resume_id, cwd=self.cwd, mcp_servers=[])
                self.resumed = True
            except Exception as e:
                logger.info("acp: session %s could not be resumed (%s): a new one", resume_id, e)
        elif resume_id:
            logger.info("acp: the agent can't resume sessions: a new one instead of %s", resume_id)
        try:
            if resp is None:
                resp = await self._conn.new_session(cwd=self.cwd, mcp_servers=[])
        except BaseException:
            await self._stack.aclose()
            raise
        self._acp_session_id = resume_id if self.resumed else resp.session_id
        self._set_context_usage(None)  # a new ACP session starts with an empty context
        self._config_options = list(resp.config_options or [])
        self._applied = {}
        self._initial = {
            o.category: o.current_value for o in self._config_options
            if getattr(o, "type", None) == "select" and getattr(o, "category", None) is not None
        }
        self._crashed = False
        if self._ask_first_mode:
            await self._apply_config("mode", self._ask_first_mode)
            if self._applied.get("mode", self._initial.get("mode")) != self._ask_first_mode:
                logger.warning("acp: session %s could not be put into mode %r", self._acp_session_id, self._ask_first_mode)
        logger.info("acp: session %s ready (cmd=%s cwd=%s resumed=%s)", self._acp_session_id, self._command[0], self.cwd,
                    self.resumed)

    @contextlib.asynccontextmanager
    async def _spawn_jailed(self, env: dict[str, str]):
        """The agent in a jail of the configured engine (agent.infra.engines.jail; `none` = unjailed)."""
        engine = await jail_engines.get_engine()
        self._jail_engine = engine.name
        argv = list(self._command)
        exe = shutil_which(argv[0], env.get("PATH"))
        if exe is None:
            raise RuntimeError(f"`{argv[0]}` not found on PATH")
        argv[0] = exe
        home = env.get("HOME")
        from agent.infra.browser import url_opener
        isolated = engine.capabilities.isolated
        spec = jail_engines.JailSpec(
            jail_id=jail_engines.new_jail_id(self.session_id or "probe"),
            role="agent" if self.session_id else "probe", cwd=self.cwd, argv=argv,
            # Jails get an allowlisted env: base vars + what the harness passed (its keys, config).
            env=filter_jail_env(env, keep=self._env.keys()) if isolated else env,
            home=home if isolated and home and home.startswith(settings.AGENT_HOMES_ROOT) else None,
            session_id=self.session_id, label=self.session_id or "probe",
            opener_dir=url_opener.dir_for_env(env) if isolated else None,  # agent-driven login opens URLs through it
            hidden=self._hidden if isolated and home and home.startswith(settings.AGENT_HOMES_ROOT) else [],
        )
        rpc_path = None
        server = cli_server.current()
        paths = engine.rpc_paths(spec) if self.session_id and server is not None else None
        if paths is not None:
            host_path, jail_url = paths
            rpc_path = spec.rpc_socket = await server.add_session_socket(self.session_id, path=host_path)
            spec.env["MRGR_RPC_URL"] = jail_url
        try:
            reader, writer, proc = await engine.spawn(spec, limit=_STREAM_LIMIT)
        except BaseException as e:
            if rpc_path and server is not None:
                await server.remove_session_socket(self.session_id)
            reason = await jail_engines.recheck(engine.name) if isinstance(e, Exception) else None
            if reason:
                raise jail_engines.JailError(reason) from e
            raise
        logger.info("acp: %s started in %s jail %s", argv[0], engine.name, proc.jail_id)
        conn = acp.ClientSideConnection(self, writer, reader)
        # Some adapters (Claude) send status notifications the ACP router doesn't know; it raises
        # Method not found and the connection logs an ERROR with traceback for each. Ignore those
        # notifications here with one debug line per method name; unknown requests keep their error.
        router = conn._conn._handler
        unknown_notified: set[str] = set()

        async def _handle(method: str, params: Any, is_notification: bool) -> Any:
            try:
                return await router(method, params, is_notification)
            except acp.RequestError as e:
                if is_notification and e.code == -32601:
                    if method not in unknown_notified:
                        unknown_notified.add(method)
                        logger.debug("acp: ignored unknown notification %s", method)
                    return None
                raise

        conn._conn._handler = _handle
        try:
            yield conn, proc
        finally:
            with contextlib.suppress(Exception):
                await conn.close()
            with contextlib.suppress(Exception):
                writer.close()
            try:
                await asyncio.wait_for(proc.wait(), timeout=2.0)
            except asyncio.TimeoutError:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), timeout=3.0)
                except asyncio.TimeoutError:
                    pass
            proc.close()
            if rpc_path and server is not None:
                await server.remove_session_socket(self.session_id)

    async def _connect(self) -> None:
        """Spawn the process and run `initialize`; no session yet, so auth can happen first."""
        self._stack = contextlib.AsyncExitStack()
        self._stderr_tail.clear()
        env = {**os.environ, **self._env}
        if settings.AGENT_USER:
            env.setdefault("HOME", "/home/mrgr")
        if self.session_id:
            env["MRGR_AGENT_SESSION_ID"] = self.session_id  # read by the `mrgr` CLI the agent may call
        drain = None
        try:
            self._conn, self._proc = await self._stack.enter_async_context(self._spawn_jailed(env))
            # The handle owns its cgroup (removed when the jail exits); this is a read-only view.
            cgroup = self._cgroup = JailCgroup.attach(self._proc.cgroup)
            drain = asyncio.create_task(self._drain_stderr())
            self._exited = asyncio.create_task(self._watch_exit())
            oom = asyncio.create_task(cgroup.watch_oom(self._on_oom_kill))
            self._stack.callback(drain.cancel)
            self._stack.callback(self._exited.cancel)
            self._stack.callback(oom.cancel)
            init = await self._conn.initialize(
                protocol_version=acp.PROTOCOL_VERSION,
                # No fs/terminal: agent works in cwd directly. Terminal *auth* is supported (harness login modal).
                # `_meta["terminal-auth"]`: the pre-spec (Zed) flag; some agents (opencode, Kilo) check only it.
                client_capabilities=s.ClientCapabilities(
                    auth=s.AuthCapabilities(terminal=True),
                    field_meta={"terminal-auth": True},
                ),
                client_info=s.Implementation(name="mrgr", version="0"),
            )
        except BaseException as e:
            line = ""
            reason = None
            try:
                if drain is not None and isinstance(e, ConnectionError):
                    line = await self._start_error(drain, env)
                    if self._proc.returncode is not None:
                        reason = await jail_engines.recheck(self._jail_engine)
            finally:
                await self._stack.aclose()
            if reason:
                raise jail_engines.JailError(reason) from e
            if line:
                raise RuntimeError(f"The agent stopped at start: {line}") from e
            raise
        self.auth_methods = list(getattr(init, "auth_methods", None) or [])
        meta = getattr(init, "field_meta", None) or {}
        steering = meta.get("steering") if isinstance(meta, dict) else None
        self._can_steer = isinstance(steering, dict) and steering.get("supported") is True
        caps = getattr(getattr(init, "agent_capabilities", None), "prompt_capabilities", None)
        self.supports_images = bool(getattr(caps, "image", False))
        scaps = getattr(getattr(init, "agent_capabilities", None), "session_capabilities", None)
        self._can_resume = getattr(scaps, "resume", None) is not None

    async def _start_error(self, drain: asyncio.Task, env: dict[str, str]) -> str:
        """The stderr line that says why the process died at the start ("" if it didn't): bwrap's
        when the jail couldn't start, else the last one. Without the values of ``env`` (keys)."""
        assert self._proc and self._exited
        await asyncio.wait({drain, self._exited}, timeout=1.0)  # the last lines may still be on their way
        if self._proc.returncode is None or not self._stderr_tail:
            return ""
        tail = list(self._stderr_tail)
        line = next((x for x in reversed(tail) if x.startswith("bwrap:")), tail[-1])
        values = {part.strip() for v in env.values() for part in v.splitlines()}
        for value in sorted(values, key=len, reverse=True):
            # Existing paths (HOME) are no secrets, and bwrap's errors are about paths.
            if len(value) >= _MASK_MIN and not (os.path.isabs(value) and os.path.exists(value)):
                line = line.replace(value, "***")
        return line[:_START_ERROR_LIMIT]

    async def _drain_stderr(self) -> None:
        # Undrained stderr fills the pipe buffer and blocks the agent mid-write.
        assert self._proc and self._proc.stderr
        async for raw in self._proc.stderr:
            line = raw.decode(errors="replace").rstrip()
            if line:
                self._stderr_tail.append(line)
                logger.warning("acp[stderr]: %s", line)

    def _on_oom_kill(self, count: int) -> None:
        # The agent itself was the victim: _watch_exit reports that as a crash instead.
        if self._closed or self._crashed or (self._proc and self._proc.returncode is not None):
            return
        what = "a process" if count == 1 else f"{count} processes"
        self._events.put_nowait(EngineNotice(
            f"**Out of memory:** the container hit its memory limit and the kernel killed {what} of this "
            "session (usually the command that was using the most memory; it fails with exit code 137)."
        ))

    def _on_tool_update(self, update: s.ToolCallStart | s.ToolCallProgress) -> None:
        # Every update is merged and the already-emitted event is refined in place: Claude's adapter
        # streams rawInput field by field, and results/diffs arrive in later updates.
        t = self._tools.setdefault(update.tool_call_id, {
            "event": None, "title": "", "kind": None, "input": None, "name": None, "path": None,
            "status": None, "output": "", "diff": "", "started": None,
        })
        if update.title:
            t["title"] = update.title
        if update.kind:
            t["kind"] = update.kind
        finished = update.status in _TOOL_DONE and t["status"] not in _TOOL_DONE
        if update.status:
            t["status"] = update.status
        if update.raw_input:
            t["input"] = update.raw_input
        if update.locations:
            t["path"] = update.locations[0].path
        meta_name = ((update.field_meta or {}).get("claudeCode") or {}).get("toolName")
        if meta_name:
            t["name"] = meta_name
        if update.content:
            # Tool-use reports carry rawInput (their text is a preview); results don't.
            is_result = isinstance(update, s.ToolCallProgress) and update.raw_input is None
            texts = []
            for item in update.content:
                if isinstance(item, s.FileEditToolCallContent):
                    t["diff"] = _unified_diff(item.path, item.old_text, item.new_text)
                elif is_result and isinstance(item, s.ContentToolCallContent) and isinstance(item.content, s.TextContentBlock):
                    texts.append(item.content.text)
            if texts:
                t["output"] = _strip_fence("\n".join(texts))
        if not t["output"] and isinstance(update.raw_output, str) and update.status in ("completed", "failed"):
            t["output"] = update.raw_output

        if finished and self._turn_active and not self._self_turn:
            # The session may cut the turn here to bring in messages that wait (AgentSession).
            running = any(o["status"] not in _TOOL_DONE for o in self._tools.values())
            self._events.put_nowait(ToolCallFinished(running=running, at=asyncio.get_running_loop().time()))
            if self._refusals and not running:
                # The whole batch has its results: the steer can't cut a tool call short.
                self._telling = asyncio.get_running_loop().create_task(self._tell_refusals())
        if t["event"] is not None:
            self._refresh_tool(t)
        # Claude's adapter opens tool calls with empty input; hold them until there is
        # something to render. Other agents may never send input, so show those at once.
        elif t["input"] or not meta_name or t["status"] not in (None, "pending"):
            self._emit_tool(t)

    async def _watch_exit(self) -> None:
        assert self._proc
        cgroup = self._cgroup
        code = await self._proc.wait()
        if not self._closed:
            self._crashed = True
            message = f"`{self._command[0]}` exited with code {code}; it will be restarted on the next prompt."
            kills = (cgroup.oom_kills() if cgroup else 0) or getattr(self._proc, "final_oom_kills", 0)
            if kills and code in (-9, 137):
                message = (f"`{self._command[0]}` was killed by the kernel: the container ran out of memory. "
                           "It will be restarted on the next prompt.")
            if self._stderr_tail:
                message += "\n\n```\n" + "\n".join(self._stderr_tail) + "\n```"
            logger.error("acp: agent process crashed (code=%s)", code)
            self._end_self_turn()
            self._events.put_nowait(EngineCrashed(message))

    async def _respawn(self) -> None:
        logger.info("acp: restarting crashed agent")
        await self._stack.aclose()
        await self._spawn()
        self._events.put_nowait(OptionsChanged(self._options()))

    # ── ACP client callbacks ──────────────────────────────────────────────────

    def _prompt_blocks(self, prompt: str, images: list[tuple[str, str]] | None) -> list:
        """The prompt text, plus images (base64, mime) when the agent advertised image support;
        otherwise the text alone (it lists the files' paths anyway)."""
        blocks: list = [acp.text_block(prompt)]
        if self.supports_images:
            blocks += [acp.image_block(data, mime) for data, mime in (images or [])]
        return blocks

    def _log_dropped(self, update: Any) -> None:
        kind = type(update).__name__
        if kind not in self._dropped_kinds:
            self._dropped_kinds.add(kind)
            logger.info("acp: %s outside a turn dropped (logged once per kind)", kind)
        else:
            logger.debug("acp: %s outside a turn dropped", kind)

    async def _refuse_self_turn(self) -> None:
        """Self-started turns are off: drop the update; cancel the turn once per burst of updates."""
        now = asyncio.get_running_loop().time()
        burst = now - self._refused_last < _SELF_TURN_QUIET
        self._refused_last = now
        if burst:
            return
        logger.info("acp: the agent started a turn by itself: cancelled (self-started turns are off)")
        if self._conn and self._acp_session_id:
            try:
                await self._conn.cancel(session_id=self._acp_session_id)
            except Exception:
                logger.warning("acp: session/cancel of a self-started turn failed", exc_info=True)

    def _begin_self_turn(self) -> None:
        logger.info("acp: the agent started a turn by itself")
        self._queue = self._self_queue = asyncio.Queue()
        self._text_buf, self._tools = [], {}
        self._turn_active = self._self_turn = True
        self._self_consumed = False
        self._self_ended.clear()
        self._self_last = asyncio.get_running_loop().time()
        self._events.put_nowait(SelfStartedTurn())

        async def watch() -> None:
            # Over after a quiet period; a tool call still open (a long command) keeps it open longer.
            loop = asyncio.get_running_loop()
            while self._self_turn:
                await asyncio.sleep(0.5)
                quiet = loop.time() - self._self_last
                tool_open = any(t["status"] in (None, "pending", "in_progress") for t in self._tools.values())
                if quiet >= _SELF_TURN_QUIET and (not tool_open or quiet >= _SELF_TURN_TOOL_WAIT):
                    self._end_self_turn()

        task = asyncio.create_task(watch())
        self._stack.callback(task.cancel)

    def _end_self_turn(self) -> None:
        if not self._self_turn:
            return
        queue = self._self_queue
        self._emit_text()
        for t in self._tools.values():
            if t["event"] is None:
                self._emit_tool(t)
        if queue is not None:
            queue.put_nowait(PromptEvent(type=PromptEventType.DONE))
        self._turn_active = self._self_turn = False
        self._queue = None
        self._self_ended.set()
        logger.info("acp: self-started turn over (no update for %s s)", _SELF_TURN_QUIET)

    def _emit_text(self) -> None:
        if self._text_buf and self._queue is not None:
            text = "".join(self._text_buf)
            self._text_buf = []
            if text.strip():
                self._queue.put_nowait(PromptEvent(type=PromptEventType.TEXT, content=text))

    def _emit_tool(self, t: dict) -> None:
        t["event"] = PromptEvent(type=PromptEventType.TOOL_USE)
        # Run time is measured from here; a call first seen already finished has no known start.
        if t["status"] not in _TOOL_DONE:
            t["started"] = time.monotonic()
        self._refresh_tool(t)
        if self._queue is not None:
            self._queue.put_nowait(t["event"])

    @staticmethod
    def _refresh_tool(t: dict) -> None:
        ev: PromptEvent = t["event"]
        raw = t["input"]
        tool_input = dict(raw) if isinstance(raw, dict) else ({"input": raw} if raw is not None else {})
        name = t["name"]  # Claude's adapter reports real tool names, which match the widgets as-is
        if not name and t["kind"] in _KIND_WIDGETS:
            # Generic ACP: reshape into the fields the Claude widgets read.
            name = _KIND_WIDGETS[t["kind"]]
            if t["path"]:
                tool_input.setdefault("file_path", t["path"])
            if name == "Bash":
                command = _shell_command(tool_input.get("command"))
                if command or t["title"]:
                    tool_input["command"] = command or t["title"]
        # A diff says more than "file updated", unless the edit failed.
        output = (t["output"] if t["status"] == "failed" else t["diff"]) or t["output"] or t["diff"]
        fields = {
            "tool_name": name or t["title"] or t["kind"] or "tool",
            "tool_input": tool_input,
            "content": t["title"],
            "tool_status": t["status"] or "",
            "tool_output": _truncate(output),
            "tool_output_chars": len(output),
        }
        # Assign only what changed: each assignment streams a patch to the UI.
        for key, value in fields.items():
            if getattr(ev, key) != value:
                setattr(ev, key, value)
        # Set once, when the call first finishes; at least 1 so a known run time is never 0 (= unknown).
        if t["status"] in _TOOL_DONE and t["started"] is not None:
            ev.tool_duration_ms = max(1, round((time.monotonic() - t["started"]) * 1000))
            t["started"] = None

    def _flush(self) -> list[PromptEvent]:
        """Emit whatever the turn left buffered and drain the queue in order."""
        self._emit_text()
        for t in self._tools.values():
            if t["event"] is None:
                self._emit_tool(t)
        events = []
        while self._queue is not None and not self._queue.empty():
            events.append(self._queue.get_nowait())
        return events

    def _options(self) -> EngineOptions:
        result = EngineOptions()
        for o in self._config_options:
            if getattr(o, "type", None) != "select":
                continue
            if o.category == "model":
                result.models, result.current_model = _flatten_options(o), o.current_value
            elif o.category == "thought_level":
                result.efforts, result.current_effort = _flatten_options(o), o.current_value
        return result

    def _set_config_options(self, options: Any) -> None:
        self._config_options = list(options or [])
        self._events.put_nowait(OptionsChanged(self._options()))

    # ── lifecycle ─────────────────────────────────────────────────────────────

    def _set_context_usage(self, usage: tuple[int, int] | None) -> None:
        if usage != self.context_usage:
            self.context_usage = usage
            self._events.put_nowait(ContextUsageChanged(usage))

    async def _apply_config(self, category: str, value: str | None) -> None:
        if not value:
            # "Default" after an explicit choice: restore what the agent started with.
            if category not in self._applied or category not in self._initial:
                return
            value = self._initial[category]
        if self._applied.get(category, self._initial.get(category)) == value:
            return
        opt = next((o for o in self._config_options if getattr(o, "category", None) == category), None)
        if opt is None:
            logger.info("acp: agent exposes no %r option; ignoring %r", category, value)
            return
        resolved = _match_option_value(opt, value)
        if resolved is None:
            logger.warning("acp: %r not among agent's %s options", value, category)
            return
        try:
            assert self._conn and self._acp_session_id
            resp = await self._conn.set_config_option(config_id=opt.id, session_id=self._acp_session_id, value=resolved)
            if getattr(resp, "config_options", None):
                self._set_config_options(resp.config_options)
            self._applied[category] = value
        except Exception:
            logger.warning("acp: failed to set %s=%r", category, value, exc_info=True)


def shutil_which(cmd: str, path: str | None) -> str | None:
    import shutil
    return cmd if os.path.isabs(cmd) else shutil.which(cmd, path=path)


def _shell_command(command: Any) -> str:
    """Codex-style agents send argv (`["bash", "-lc", "ls"]`); the widget wants the command line."""
    if isinstance(command, str):
        return command
    if isinstance(command, list) and command:
        argv = [str(a) for a in command]
        if len(argv) == 3 and argv[1] in ("-c", "-lc"):
            return argv[2]
        return shlex.join(argv)
    return ""


def _strip_fence(text: str) -> str:
    """Claude's adapter wraps command output in a ```console block."""
    lines = text.strip().split("\n")
    if len(lines) >= 2 and lines[0].startswith("```") and lines[-1] == "```":
        return "\n".join(lines[1:-1])
    return text


def _unified_diff(path: str, old: str | None, new: str) -> str:
    return "".join(difflib.unified_diff(
        (old or "").splitlines(keepends=True), new.splitlines(keepends=True),
        fromfile=path if old is not None else "/dev/null", tofile=path,
    ))


def _truncate(text: str) -> str:
    return text if len(text) <= _OUTPUT_LIMIT else text[:_OUTPUT_LIMIT] + "\n… (truncated)"


def _match_option_value(opt: Any, wanted: str) -> str | None:
    """Accept the value id, display name, or the id without its "provider/" prefix (pi)."""
    flat = []
    for item in getattr(opt, "options", None) or []:
        flat.extend(getattr(item, "options", None) or [item])  # select groups nest options
    w = wanted.lower()
    for o in flat:
        if o.value.lower() == w or o.name.lower() == w:
            return o.value
    # Suffix match on "/" boundaries so "deepseek/deepseek-v4-pro" finds "openrouter/deepseek/deepseek-v4-pro".
    bare = [o.value for o in flat if o.value.lower().endswith("/" + w)]
    return bare[0] if len(bare) == 1 else None  # ambiguous across providers -> refuse


def _flatten_options(opt: Any) -> list[AgentOption]:
    result = []
    for item in opt.options or []:
        if getattr(item, "options", None) is not None:  # SessionConfigSelectGroup
            result.extend(AgentOption(value=o.value, name=o.name, group=item.name) for o in item.options)
        else:
            # pi encodes provider as "provider/..." in both value and name; lift it into a group.
            group, _, rest = item.value.partition("/")
            if rest:
                name = item.name[len(group) + 1:] if item.name.startswith(group + "/") else item.name
                result.append(AgentOption(value=item.value, name=name, group=group))
            else:
                result.append(AgentOption(value=item.value, name=item.name.split(": ", 1)[-1]))
    return result


def _context_turn(baseline: int, reports: list[int]) -> dict | None:
    """A turn's tokens estimated from the context sizes the agent reported, for agents that report no usage:
    the context growth since the turn started is new (non-cached) input and output; with several reports
    (one per model request), each request re-read the context it started from, so the sum of the reports
    minus that growth was read again (cached). One report may be once per turn: nothing counted as cached.
    None when there's no report or the context shrank (compaction, a new session)."""
    if not reports:
        return None
    growth = reports[-1] - baseline
    if growth < 0:
        return None
    cached = max(0, sum(reports) - growth) if len(reports) > 1 else 0
    return {"growth": growth, "cached": cached, "reports": len(reports)}


def _usage(u: Any) -> dict | None:
    """The prompt response's token usage (ACP `Usage`), in mrgr's field names."""
    if u is None:
        return None
    get = (lambda k: u.get(k)) if isinstance(u, dict) else (lambda k: getattr(u, k, None))
    pick = lambda *keys: next((int(v) for k in keys if (v := get(k)) is not None), 0)  # noqa: E731
    return {
        "input": pick("input_tokens", "inputTokens"),
        "output": pick("output_tokens", "outputTokens"),
        "cache_read": pick("cached_read_tokens", "cachedReadTokens"),
        "cache_write": pick("cached_write_tokens", "cachedWriteTokens"),
        "thought": pick("thought_tokens", "thoughtTokens"),
        "total": pick("total_tokens", "totalTokens"),
    }
