"""What the agent traces. Every coverage rule lives here: the traced code carries no markers for it.

Syntax: "pkg.mod" = exactly that module, "pkg.**" = the package with all its submodules; an EXCLUDE entry may
also name "pkg.mod.Class", "pkg.mod.Class.method" or "pkg.mod.func". Exclude wins. SPAN_CAPS patterns cover
the name and everything under it; the longest pattern wins.

Imported first by the agent process (agent/cli.py). With tracing off (no OTEL exporter in the env) nothing
is installed and the plain code runs. Every function and method of an included module gets a span named
"<module>.<qualname>" (without the "agent." prefix); generators, properties, dunders, nested functions and
pydantic hooks are never traced. Mechanism: common/tracing_imports.py (_lib/common, shared with backend-api).
Explicit @traced(...) in the code stays only where it carries more than coverage: the span name or
trace.kind of a root (rpc, session, ws, named background jobs), extra attributes, args=False.
"""
from common.tracing import configure_span_caps, configure_span_names, tracing_requested

INCLUDE = [
    "agent.app.**",
    "agent.infra.**",
]

EXCLUDE = [
    # Long-lived loops (process / session lifetime): a span would stay open for hours.
    "agent.app.agent.agent_session.AgentSession._execute_engine",
    "agent.app.browser.browser_session.BrowserSession._run",
    "agent.app.browser.browser_session.BrowserSession._sync_loop",
    "agent.app.browser.browser_session.BrowserSession._small_loop",
    "agent.app.deployment.terminal_session.TerminalSession._setup_and_stream",
    "agent.app.harness.harness.Harness._watch_env_file",
    "agent.app.harness.harness_catalog.HarnessCatalog._refresh_loop",
    "agent.app.notifications.NotificationOutbox.run",
    "agent.app.repository.managed.managed_repository_workspace.ManagedRepositoryWorkspace._file_monitoring_loop",
    "agent.app.repository.managed.managed_repository_workspace.ManagedRepositoryWorkspace._periodic_refresh_loop",
    "agent.app.repository.physical.physical_repository.PhysicalRepository._file_monitoring_loop",
    "agent.app.repository.physical.physical_repository.PhysicalRepository._periodic_refresh_loop",
    "agent.app.sandbox_session.SandboxSession._watch_directory",
    "agent.app.sandbox_session.SandboxSession._watch_file",
    "agent.app.team.project_team.ProjectTeam._soft_steer",
    "agent.app.team.telegram.TelegramOps._tg_poll",
    "agent.app.team.timers.TimerOps._timer_loop",

    # Per streamed event: volume, the parent span covers it.
    "agent.app.agent.agent_session.AgentSession._show",
    "agent.app.agent.agent_session.AgentSession._save",
    "agent.app.agent.agent_session.Prompt.dump_events",
    "agent.app.agent.agent_session.Prompt.dump_head",
    "agent.app.agent.agent_session.Prompt.log_line",
    "agent.app.agent.agent_session._stored",
    "agent.app.agent.history_store.running_key",
    "agent.app.agent.history_store.log_key",

    # Run for every message of the log at a project open: volume, the restore span covers them.
    "agent.app.team.message_log.is_open",
    "agent.app.team.project_team.in_member_chat",
    "agent.app.team.project_team.ProjectTeam._forget_if_unused",
    "agent.app.team.project_team.ProjectTeam._is_open",
    "agent.app.team.project_team.ProjectTeam._remember",
    "agent.app.team.project_team.ProjectTeam._tail_keys",
    "agent.app.team.project_messages.is_project",
    "agent.app.team.project_team._is_member",
    "agent.app.team.telegram.is_human",

    # Run for every task of the session state a page gets when it connects: volume, the span of the send covers them.
    "agent.app.team.tasks._atts_dump",
    "agent.app.team.tasks._description_comment_index",
    "agent.app.team.tasks._leave_out_texts",
    "agent.app.team.tasks._task_summary",
    "agent.app.team.tasks._texts_rev",
    "agent.app.team.tasks.project_task_stub",
    "agent.app.team.tasks.task_stub",

    # Trivial lookups/appends called on their own from untraced loops: would be 1-span roots.
    "agent.app.agent.agent_session.AgentSession._apply_options",
    "agent.app.harness.harness_catalog.HarnessCatalog._launch_env",
    "agent.app.jails.JailRegistry.add",
    "agent.app.session.Session._vault_info",
    "agent.app.browser.browser_session.BrowserSession._set_small_whep_url",
    "agent.infra.browser.session.BrowserSessionManager.get",
    "agent.app.team.timers._utcnow",
    "agent.app.deployment.terminal_session.TerminalSession._append_output",  # per output chunk
    "agent.infra.terminal.session.TerminalSession.append",  # per output chunk
    # Starts the deploy's own trace, linked to the current span: a span around it would be the link target.
    "agent.app.deployment.deployment_service.DeploymentService._deploy_run",
    # Pure helpers inside the refresh tick (cached reads, many calls per tick, < 1 ms).
    "agent.app.repository.managed.state.RepositoryStateData",
    "agent.app.repository.managed.state.WorktreeStateData",
    "agent.infra.engines.kv.base._Transaction",
    "agent.infra.engines.kv.base.KVStorageEngine.peek",
    "agent.infra.engines.kv.base.KVStorageEngine.exists",
    "agent.infra.engines.kv.base.KVStorageEngine._raw_sync",
    "agent.infra.engines.kv.file.FileKVStorageEngine._load_sync",
    "agent.infra.engines.kv.base.KVStorageEngine._take",
    "agent.infra.engines.kv.base.KVStorageEngine._check_no_lock",
    "agent.infra.engines.kv.base.KVStorageEngine._take_list",
    "agent.infra.engines.kv.base.KVStorageEngine._release",
    "agent.infra.engines.kv.base.run_write",
    "agent.infra.engines.kv.get_file_kv_storage_engine",
    "agent.infra.engines.kv.file.FileKVStorageEngine._file",
    "agent.infra.engines.kv.file.FileKVStorageEngine._write_out",
    "agent.infra.engines.kv.file.FileKVStorageEngine._make_folder",
    "agent.infra.engines.kv.file.FileKVStorageEngine._open",

    # ---- infra ----
    # The package imported before the hook (tracing itself is common.tracing, outside INCLUDE).
    "agent.infra",

    # Code of helper processes (run with -m outside the agent process, never wired): the agent imports only
    # constants / small helpers from them.
    "agent.infra.mrgr_cli.**",
    "agent.infra.browser.host",
    "agent.infra.jail.daemon",
    "agent.infra.jail.netns",
    "agent.infra.jail.run",
    "agent.infra.engines.jail.common.port_helper",
    "agent.infra.engines.jail.conformance",

    # The status line: its 5 s loop runs forever, track() is called for every tracked object.
    "agent.infra.logging.status_log",
    # The watcher of the event loop: beats as long as the process, and writes its own spans.
    "agent.infra.logging.loop_watch",

    # Long-lived loops and pumps (process / session / connection lifetime): a span would stay open for hours.
    "agent.infra.transport.server_connection.connect_mrgr_server",
    "agent.infra.jail.cgroup.JailCgroup.watch_oom",
    "agent.infra.jail.client.JailProcess._watch",
    "agent.infra.browser.input.InputInjector._worker",
    "agent.infra.browser.session.BrowserSessionManager._inactivity_watchdog",
    "agent.infra.browser.jailed.BrowserJail._read",
    "agent.infra.browser.cdp_session.CDPSession._run",
    "agent.infra.browser.cdp_session.CDPSession._read_loop",
    "agent.infra.browser.cursor.CursorTracker._poll",
    "agent.infra.browser.jail_proxy.pipe",
    "agent.infra.browser.jail_proxy.splice",
    "agent.infra.xsession.session.XSession._read_small_error",
    "agent.infra.xsession.x11.stderr_tail",
    "agent.infra.engines.agent.acp.acp.AcpAgentEngine._drain_stderr",
    "agent.infra.engines.jail.common.egress_proxy",  # per proxied connection (one per agent HTTP request); ensure() once
    "agent.infra.jail.cgroup.JailCgroup.oom_kills",  # polled every second per agent by watch_oom / _watch_exit
    "agent.infra.jail.cgroup._read_events",
    # Process-lifetime waits: a span would stay open as long as the process.
    "agent.infra.engines.agent.acp.acp.AcpAgentEngine._watch_exit",
    "agent.infra.engines.jail.process.ProcessHandle.wait",
    "agent.infra.engines.jail.process.ProcessHandle._reap",
    "agent.infra.jail.client.JailProcess.wait",
    "agent.infra.terminal.worker.Worker.wait",
    "agent.infra.browser.jailed.RemoteProc.wait",
    "agent.infra.terminal.worker.Worker._reader",
    "agent.infra.terminal.session.TerminalSession._bg_reader",

    # Per message / event / keystroke (volume; the rpc / acp root above already covers it).
    "agent.infra.transport.server_connection.WsClientTransport.send_text",
    "agent.infra.transport.server_connection.ServerConnection._get_dispatch_context_extra",
    "agent.infra.transport.server_connection.ServerConnection._post_dispatch",
    "agent.infra.transport.cli_server.WsServerTransport.send_text",
    "agent.infra.transport.cli_server.CliConnection._get_dispatch_context_extra",
    # Opens / enters the command's 'mrgr <command>' span itself: an auto span around it would be a stray root.
    "agent.infra.transport.cli_server.CliServer._handle",
    "agent.infra.transport.cli_server.CliConnection._dispatch_and_reply",
    "agent.infra.transport.cli_server._started_ns",  # runs before the command's span exists: would be a 1-span root
    "agent.infra.transport.browser_session.BrowserSession.send_change_event",
    "agent.infra.jail.client._send",
    "agent.infra.jail.client._LineReader.read",
    "agent.infra.terminal.terminal_buffer.TerminalBuffer",
    "agent.infra.terminal.worker.Worker.write",
    "agent.infra.browser.cdp_session.CDPSession.send_cmd",
    "agent.infra.browser.cdp_session.CDPSession._dispatch",
    "agent.infra.browser.cdp_monitor.CDPMonitor._on_cdp_event",
    "agent.infra.browser.input.InputInjector._dispatch",
    "agent.infra.browser.jailed.BrowserJail._send",
    "agent.infra.engines.agent.acp.acp.AcpAgentEngine._emit_text",
    "agent.infra.engines.agent.acp.acp.AcpAgentEngine._emit_tool",
    "agent.infra.engines.agent.acp.acp.AcpAgentEngine._on_tool_update",
    "agent.infra.transport.browser_session_registry.BrowserSessionRegistry.get",  # lookup per rpc / session message
    "agent.infra.transport.browser_session.BrowserSession.flush_pending_changes",  # per message
    "agent.infra.terminal.session.TerminalSession.is_alive",  # per output chunk
    "agent.infra.engines.deployment.dtool.dtool._report_phase",  # per deploy output line (the deploy's step spans)

    # Tiny pure helpers called per path / per line (and per-line helpers see file contents).
    "agent.infra.engines.repository.jj.cli.run",  # retry wrapper around _run, whose span (with jj.command) is the command
    "agent.infra.engines.repository.jj.cli.JJManager._jj",  # pass-through: the JJManager method and _run spans name the command
    "agent.infra.engines.sandbox.get_local_sandbox_engine",  # factories: a constructor call, else 1-span roots
    "agent.infra.engines.sandbox.get_local_storage_sandbox_engine",
    "agent.infra.engines.sandbox.get_global_storage_sandbox_engine",
    "agent.infra.engines.repository.jj.cli.parse_summary",  # parsers / revset builders inside the tick, < 1 ms each
    "agent.infra.engines.repository.jj.cli.to_changes",  # (the jj command, _run, _snapshot, _summary, _count stay)
    "agent.infra.engines.repository.jj.worktree.commits_revset",
    "agent.infra.engines.repository.jj.cli._clean_description",
    "agent.infra.engines.repository.jj.cli._parse_commits",
    "agent.infra.engines.repository.jj.cli.q",
    "agent.infra.engines.repository.jj.cli.toml",
    "agent.infra.engines.repository.jj.cli.fileset",
    "agent.infra.engines.code_search.get_code_search_engine",  # factory
    "agent.infra.engines.code_search.ripgrep._parse",  # per rg output line
    "agent.infra.engines.code_search.ripgrep._preview",
    "agent.app.code_search.code_search_context.CodeSearchContext._parse_ref",  # per text of a resolve call
    "agent.app.code_search.code_search_context.CodeSearchContext._to_symbol",  # per workspace/symbol item
    "agent.app.code_search.code_search_context.CodeSearchContext._wants",
    "agent.app.code_search.code_search_context.CodeSearchContext._sync_servers",  # per search
    "agent.app.code_search.code_search_context._ext",  # per project file
    "agent.app.code_search.language_server_run.LanguageServerRun._append_stderr",  # per stderr chunk
    "agent.app.code_search.language_server_run.LanguageServerRun._flush_stderr",
    "agent.app.code_search.language_server_run.LanguageServerRun.extensions",
    "agent.app.code_search.language_server_run.LanguageServerRun._fail",
    "agent.app.code_search.language_server_run.LanguageServerRun._notified",  # per server notification
    "agent.app.code_search.language_server_run.LanguageServerRun._clear_diagnostics",
    "agent.app.code_search.language_server_run._diagnostic",  # per diagnostic
    "agent.app.language_server.language_server_catalog.LanguageServerCatalog._refresh_loop",  # forever
    "agent.app.language_server.language_server_catalog.LanguageServerCatalog.ready_servers",  # per search
    "agent.app.language_server.language_server_catalog.LanguageServerCatalog.watch",
    "agent.app.language_server.language_server_catalog._fmt_bytes",
    # LSP client: read loops live as long as the server; per-message helpers. Kept: start, initialize,
    # workspace_symbol, definition, request, stop (server start / initialize / workspace/symbol / definition / exit).
    "agent.infra.engines.lsp.client.LspClient._read_loop",
    "agent.infra.engines.lsp.client.LspClient._stderr_loop",
    "agent.infra.engines.lsp.client.LspClient._dispatch",
    "agent.infra.engines.lsp.client.LspClient._send",
    "agent.infra.engines.lsp.client.LspClient._fail_pending",
    "agent.infra.engines.lsp.client.LspClient.notify",
    "agent.infra.engines.lsp.client.path_to_uri",
    "agent.infra.engines.lsp.client.uri_to_path",  # per workspace/symbol item
    # mason registry parsing: per package of the registry.
    "agent.infra.engines.lsp.mason_registry._render",
    "agent.infra.engines.lsp.mason_registry._parse_purl",
    "agent.infra.engines.lsp.mason_registry._pick_asset",
    "agent.infra.engines.lsp.mason_registry._parse_package",
    "agent.infra.engines.lsp.mason_registry._targets",
    "agent.infra.engines.lsp.mason_registry._server_bin",
    "agent.infra.engines.lsp.mason_registry._launch_spec",
    "agent.infra.engines.lsp.mason_registry._snapshot",
    "agent.infra.engines.lsp.mason_registry._default_args",
    "agent.infra.engines.lsp.mason_registry._bin_command",
    "agent.infra.engines.lsp.mason_registry._load_cached",
    "agent.infra.engines.lsp.mason_registry._cache_root",
    "agent.infra.engines.lsp.mason_registry._registry_path",
    "agent.infra.engines.lsp.mason_registry._server_dir",
    "agent.infra.engines.lsp.mason_registry._install_dir",
    "agent.infra.engines.lsp.mason_registry.get",
    "agent.infra.engines.lsp.mason_registry.extensions_for",
    "agent.infra.engines.lsp.mason_registry.language_id",
    "agent.infra.engines.lsp.mason_registry.launch_command",
    "agent.infra.engines.lsp.mason_registry._read_manifest",
    "agent.infra.engines.lsp.mason_registry.MasonPackage",
]

# Span cap, the safety net for what EXCLUDE misses: a span older than this is ended and marked truncated=true
# (the function keeps running) and nothing more is recorded below it, except declared roots
# (@traced(..., kind=...)), which then start their own trace. A WARNING names each truncated span.
SPAN_CAP_SECONDS = 120

# Per-pattern caps in seconds (None = no cap), only for operations shown to take longer than the default.
SPAN_CAPS: dict[str, float | None] = {
    # CLI calls without a client timeout (worktree commit / sync / status, deployment stop / restart / deploy).
    "agent.api.handlers.cli._handle_cli_rpc_call": 1800,
    # A language server install runs npm/pip/go/cargo/gem or a download: minutes (mason_registry._INSTALL_TIMEOUT).
    "agent.app.language_server.language_server_catalog.LanguageServerCatalog._run_install": 1800,
    "agent.infra.engines.lsp.mason_registry.install": 1800,
}

configure_span_caps(SPAN_CAP_SECONDS, SPAN_CAPS)
configure_span_names("agent.")  # span names without the "agent." prefix, as before the shared module

if tracing_requested():
    from common import tracing_imports

    tracing_imports.install(INCLUDE, EXCLUDE)
