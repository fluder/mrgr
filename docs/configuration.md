# Configuration reference

Environment variables of the agent container, set with `-e` in a `docker run` command or under `environment:` in `docker-compose.hybrid.yml`.

## Agent container

Source: `agent/Dockerfile`.

| Variable | Required | Default | Description |
|---|---|---|---|
| `MRGR_API_URL` | yes | — | Backend URL: `https://mrgr.io`. |
| `MRGR_TOKEN` | yes | — | Agent auth token. |
| `MRGR_ROOT_FOLDER` | no | `/workspace` | Workspace root inside the container. |
| `PUID` | no | `1000` | Host UID mapped to the in-container `mrgr` user. Set to your host user's UID. |
| `PGID` | no | `1000` | Host GID. |
| `MRGR_JAIL_ENGINE` | no | `fence` | Sandbox engine: `fence`, `nsjail`, `auto`, `none`. **Settings → Sandbox** can override it for the whole agent. |
| `MRGR_BROWSER_NET` | no | `open` | Browser jail network: `open` or `strict`. Agent, login and terminal jails are always strict. |
| `MRGR_DATA_ROOT` | no | `/mrgr` | Root for all runtime data. |
| `MRGR_BROWSER_STREAM_TIMEOUT` | no | `60` | Idle live-browser stream timeout (seconds). |
| `MRGR_CORE_MEMORY_MIN` | no | `300M` | cgroup `memory.min` for mrgr core (requires `--privileged`). |
| `MRGR_EXTRA_CA` | no | _(unset)_ | Path inside the container to a PEM file with extra CA certificates to trust at runtime (e.g. a TLS-intercepting proxy). Added to the system bundle and exported as `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, `PIP_CERT` and `NODE_EXTRA_CA_CERTS` for the agent, its sandboxes and terminal shells. The in-app browser (Chromium) trusts it too, through its NSS database. Unreadable file: logged, start continues without it. |

Example with an extra CA:

```bash
podman run ... -v ./ca.pem:/etc/mrgr/extra-ca.pem:ro -e MRGR_EXTRA_CA=/etc/mrgr/extra-ca.pem <image>
```
