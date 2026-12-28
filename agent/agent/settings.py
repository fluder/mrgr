import os

import httpx

from agent.log import ENABLED_ASPECTS
from agent.log import connection as logger

ROOT_FOLDER: str
API_URL: str
TOKEN: str
AGENT_SESSIONS_ROOT: str | None = None
LOG_ASPECTS: str = ",".join(ENABLED_ASPECTS)
BROWSER_STREAM_TIMEOUT: float = 60.0
LOG_FOLLOW_TIMEOUT: float = 150.0  # a followed service log; browsers slow the timers of a hidden page to one a minute
BROWSER_SMALL_STREAM_TIMEOUT: float = 10.0  # the small video of a browser session (cards)
MEDIAMTX_RTSP_URL: str = os.getenv("MRGR_MEDIAMTX_RTSP_URL", "rtsp://mediamtx:8554")
MEDIAMTX_WHEP_URL: str = os.getenv("MRGR_MEDIAMTX_WHEP_URL", "")
# Timeout of a fetch / push of a managed repository (and of a plain git clone); importing one
# (jj git clone) has none.
CLONE_TIMEOUT: float = float(os.getenv("MRGR_CLONE_TIMEOUT", "60"))
REMOTE_ANSWER_TIMEOUT: float = 20.0  # a new remote of a project has to answer within
# jj (Jujutsu) binary driving managed repositories, and the timeout of one jj command.
JJ_BINARY: str = os.getenv("MRGR_JJ_BINARY", "jj")
JJ_TIMEOUT: float = float(os.getenv("MRGR_JJ_TIMEOUT", "120"))
# How many jj processes outside write jobs (reads) run at once, over all repositories; the others
# wait for a free slot. Calls of write jobs use a pool of their own (JJ_MAX_PARALLEL_WRITES).
JJ_MAX_PARALLEL_READS: int = max(1, int(os.getenv("MRGR_JJ_MAX_PARALLEL_READS", "8")))
# How many jj processes of write jobs run at once, over all repositories (a pool of its own).
JJ_MAX_PARALLEL_WRITES: int = max(1, int(os.getenv("MRGR_JJ_MAX_PARALLEL_WRITES", "4")))
# All managed runtime state lives under a single data root so it can be backed by
# one volume; individual subdirs can still be overridden explicitly if needed.
DATA_ROOT: str = os.getenv("MRGR_DATA_ROOT", "/mrgr")
DEPLOYMENTS_ROOT: str = os.getenv("MRGR_DEPLOYMENTS_PATH") or os.path.join(DATA_ROOT, "deployments")
LOCAL_STORAGE_FOLDER: str = os.getenv("MRGR_LOCAL_STORAGE_FOLDER") or os.path.join(DATA_ROOT, "local_storage")
AGENT_USER: str | None = os.getenv("MRGR_AGENT_USER")
# Optional directory of prompt templates overriding the built-ins in agent/app/agent/prompts/templates.
PROMPTS_DIR: str | None = os.getenv("MRGR_PROMPTS_DIR") or None
# Local endpoint the `mrgr` CLI (run by agent subprocesses) talks to; the CLI reads MRGR_RPC_URL.
CLI_RPC_HOST: str = os.getenv("MRGR_CLI_RPC_HOST", "127.0.0.1")
CLI_RPC_PORT: int = int(os.getenv("MRGR_CLI_RPC_PORT", "7771"))
ACP_REGISTRY_URL: str = os.getenv("MRGR_ACP_REGISTRY_URL", "https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json")
# Offer the scripted mock agent (harness "acp-mock", for UI tests). Off: it is neither listed nor launchable.
MOCK_AGENT: bool = os.getenv("MRGR_MOCK_AGENT", "").strip().lower() in ("1", "true", "yes", "on")
# Cached registry and downloaded agent binaries.
ACP_CACHE_ROOT: str = os.getenv("MRGR_ACP_CACHE_ROOT") or os.path.join(DATA_ROOT, "acp")
# Language servers: the mason-registry release (LSP packages) and where they are installed.
LSP_REGISTRY_URL: str = os.getenv(
    "MRGR_LSP_REGISTRY_URL", "https://github.com/mason-org/mason-registry/releases/latest/download/registry.json.zip")
LSP_CACHE_ROOT: str = os.getenv("MRGR_LSP_CACHE_ROOT") or os.path.join(DATA_ROOT, "lsp")
# Install is refused while the cache is over this size (no eviction).
LSP_CACHE_MAX_BYTES: int = int(os.getenv("MRGR_LSP_CACHE_MAX_BYTES") or 4 * 1024 ** 3)
# One HOME per ACP agent (logins, config), so resetting an agent means deleting one folder.
# Under the mrgr home: that's the persisted volume.
AGENT_HOMES_ROOT: str = os.getenv("MRGR_AGENT_HOMES_ROOT") or os.path.join(os.path.expanduser("~"), ".mrgr", "agents")


def init_from_click(params: dict) -> None:
    globals().update({k.upper(): v for k, v in params.items()})


async def fetch_server_settings() -> None:
    """MediaMTX URLs for this account: streams live under ``<account id>/`` and are published with the
    account's stream key (the server lets only that account publish and read them)."""
    from agent.infra.xsession.x11 import redact_url

    url = API_URL.rstrip("/") + "/api/config/mediamtx/"
    try:
        async with httpx.AsyncClient() as client:
            resp = await client.get(url, timeout=10)
            resp.raise_for_status()
            data = resp.json()
            resp = await client.get(API_URL.rstrip("/") + "/api/account/stream-key/",
                                    headers={"Authorization": f"Bearer {TOKEN}"}, timeout=10)
            resp.raise_for_status()
            account_id, key = resp.json()["account_id"], resp.json()["key"]
            scheme, _, rest = data["rtsp_url"].rstrip("/").partition("://")
            globals().update({
                "MEDIAMTX_RTSP_URL": f"{scheme}://{account_id}:{key}@{rest}/{account_id}",
                "MEDIAMTX_WHEP_URL": f"{data['whep_url'].rstrip('/')}/{account_id}" if data["whep_url"] else "",
            })
            logger.info("MediaMTX config: rtsp=%r whep=%r", redact_url(MEDIAMTX_RTSP_URL), MEDIAMTX_WHEP_URL)
    except Exception:
        logger.warning("Failed to fetch MediaMTX config from %s, using defaults", url, exc_info=True)
