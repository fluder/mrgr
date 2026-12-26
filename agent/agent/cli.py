# First, before any module it names: what is traced (agent/instrumentation.py; nothing when tracing is off).
import agent.instrumentation  # noqa: F401  isort: skip
import asyncio
import faulthandler
import logging
import logging.config
import os
import signal

import click

from common.router import Router
from agent.api.handlers import router as handlers_router
from agent.api.handlers.cli import router as cli_router
from agent.api.producers import router as producers_router
from agent.infra.engines import jail as jail_engines
from agent.infra.transport.cli_server import CliServer
from agent.infra.transport.server_connection import ServerConnection, connect_mrgr_server
from agent.app import ssh_keys_catalog as ssh_keys_module
from agent.app import jail_settings as jail_settings_module
from agent.app.team import catalog as team_catalog_module
from agent.app.team import project_links as project_links_module
from agent.app.harness import initialize_harness_catalog
from agent.app.language_server import initialize_language_server_catalog
from agent.app.session import Session
from agent.log import ALL_ASPECTS, ENABLED_ASPECTS, SafeFormatter, aspect_logger_config
import agent.settings as settings
from common.tracing import install_task_factory, setup_tracing

# `kill -USR1 <pid>` dumps every thread's C/Python stack to stderr — the only reliable
# way to tell whether the event loop is truly stuck in a blocking call (vs. an
# apparent freeze that's actually a stalled log stream) without installing py-spy.
faulthandler.register(signal.SIGUSR1, all_threads=True)


@click.command()
@click.option(
    "--root-folder",
    required=True,
    help="Root folder of the project to work on",
    envvar="MRGR_ROOT_FOLDER",
)
@click.option(
    "--api-url",
    required=True,
    help="Base URL of the mrgr backend API",
    envvar="MRGR_API_URL",
)
@click.option(
    "--token",
    required=True,
    help="Auth token",
    envvar="MRGR_TOKEN",
)
@click.option(
    "--agent-sessions-root",
    default=None,
    help="Root folder for persisted agent session history (overrides per-project .mrgr/agent_sessions)",
    envvar="MRGR_AGENT_SESSIONS_PATH",
)
@click.option(
    "--log-aspects",
    default=",".join(ENABLED_ASPECTS),
    help=f"Comma-separated log aspects to enable at DEBUG (others stay at WARNING). Choices: {', '.join(ALL_ASPECTS)}",
    envvar="MRGR_LOG_ASPECTS",
)
def main(root_folder: str, api_url: str, token: str, agent_sessions_root: str | None, log_aspects: str):
    settings.init_from_click(locals())
    enabled = [a.strip() for a in settings.LOG_ASPECTS.split(",") if a.strip()]
    logging.config.dictConfig({
        "version": 1,
        # Keep loggers created before this setup enabled (early modules and third-party libraries).
        "disable_existing_loggers": False,
        "formatters": {
            "standard": {
                "()": SafeFormatter,
                "format": "%(asctime)s %(levelname)s [%(name)s] [%(filename)s:%(lineno)d] %(message)s"
            },
        },
        "handlers": {
            "default": {
                "level": "DEBUG",
                "class": "logging.StreamHandler",
                "formatter": "standard",
            },
            "libraries": {"level": "WARNING", "class": "logging.StreamHandler", "formatter": "standard"},
        },
        "root": {"handlers": ["libraries"], "level": "WARNING"},  # libraries: their errors in the same format
        "loggers": {
            "agent": {
                "handlers": ["default"],
                "level": "DEBUG",
                "propagate": False,
            },
            "services": {
                "handlers": ["default"],
                "level": "DEBUG",
                "propagate": False,
            },
            **{name: {"handlers": ["default"], "level": "DEBUG", "propagate": False}
               for name in ("common.tracing", "common.tracing_imports")},  # shared tracing (_lib/common)
            **aspect_logger_config(enabled),
        },
    })

    setup_tracing("mrgr-agent")

    router = Router()
    router.include(handlers_router)
    router.include(producers_router)
    conn = ServerConnection(router=router, session_factory=Session)

    jail_engines.cleanup_stale()  # agent process trees and jail dirs left by a previous mrgr-agent

    async def _run() -> None:
        install_task_factory()  # first in the loop: no task joins the trace of the call that started it
        from agent.infra.logging import loop_watch
        loop_watch_task = asyncio.create_task(loop_watch.run())  # blocks of the loop as spans, the start included
        from agent.migrations.managed_repository_layout import migrate_all
        await migrate_all()  # managed repositories' storage folders, before any is opened
        from agent.migrations import runner
        await asyncio.to_thread(runner.run_all, settings.LOCAL_STORAGE_FOLDER)
        await settings.fetch_server_settings()
        ssh_keys_module.ssh_keys_catalog = await ssh_keys_module.SSHKeysCatalog.restore()
        jail_settings_module.jail_settings = await jail_settings_module.JailSettings.restore()
        team_catalog_module.team_catalog = await team_catalog_module.TeamCatalog.restore()
        project_links_module.project_links = await project_links_module.ProjectLinks.restore()
        await initialize_harness_catalog()
        await initialize_language_server_catalog()
        cli_server = CliServer(cli_router, settings.CLI_RPC_HOST, settings.CLI_RPC_PORT)
        await cli_server.start()
        from agent.app.notifications import outbox
        outbox_task = asyncio.create_task(outbox.run(conn))
        from agent.app.project_catalog import restore_projects
        projects_task = asyncio.create_task(restore_projects())  # with Telegram bots or linked: they work unopened
        from agent.infra.logging import status_log
        status_task = asyncio.create_task(status_log.run())  # one 'status:' line every 5 s (status_log._INTERVAL)
        loop = asyncio.get_running_loop()
        loop.add_signal_handler(signal.SIGTERM, lambda: loop.create_task(_stop()))
        try:
            await connect_mrgr_server(conn)
        finally:
            outbox_task.cancel()
            projects_task.cancel()
            status_task.cancel()
            loop_watch_task.cancel()
            await cli_server.stop()

    async def _stop() -> None:
        """A stop (SIGTERM): held member drafts go out first (5 s at most), then the process ends
        at once, as without a handler."""
        from agent.app.team.project_team import send_all_drafts
        try:
            await asyncio.wait_for(send_all_drafts(), 5)
        except BaseException:
            logging.getLogger(__name__).warning("held drafts not sent at shutdown", exc_info=True)
        finally:
            logging.shutdown()
            os._exit(128 + signal.SIGTERM)

    asyncio.run(_run())


if __name__ == "__main__":
    main()
