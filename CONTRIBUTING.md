# Contributing to mrgr

Thanks for your interest. mrgr is alpha software built by one maintainer, so expect rough edges in the dev setup too. If something here doesn't work for you, an issue or a PR that fixes this file is a welcome first contribution.

## Project layout

| Folder | What it is |
|---|---|
| `agent/` | The agent: Python service that runs coding agents (ACP), jails, terminals, the live browser, repositories and deployments. Also the `mrgr` CLI. |
| `backend/` | FastAPI backend: accounts, projects, the relay between browsers and agents, the SSE stream. |
| `frontend/` | Web app (React 17, MobX, TypeScript, webpack). |
| `notifications/` | Push notification service. |
| `_lib/` | Shared Python libraries (`common`, `api_interface`, `entity_stream`), built into the `mrgr_lib` base image. |

More detail: [docs/structure.md](docs/structure.md).

## Dev setup

You need Linux, Docker, Python 3.12 and Node.js 22.

```bash
git clone https://github.com/fluder/mrgr.git
cd mrgr
```

### Run it locally

Build and run the agent container against mrgr.io: see [Running the agent container](docs/agent-container.md) and `docker-compose.hybrid.yml`.

## Codegen

The frontend's MobX stores and RPC error classes are generated from the agent's Python models. Regenerate after changing an `@observable` class or an `RpcError` in `agent/`, and commit the generated files with your change:

```bash
cd frontend
PYTHONPATH=$PWD/../agent MRGR_LOCAL_STORAGE_FOLDER=$(mktemp -d) npm run codegen
```

- Output: `frontend/app_store/agent/*.generated.ts` (stores) and `frontend/app_store/errors/` (errors).
- **`PYTHONPATH` gotcha:** `mrgr-codegen` (installed with the agent package, `pip install -e agent`) imports the `agent` package. Without `PYTHONPATH` pointing at your checkout it may pick up another installed copy of `agent` and silently generate stores from old code.
- `MRGR_LOCAL_STORAGE_FOLDER` keeps the import from writing into your real data folder.

How the models map to TypeScript: [docs/app-model-frontend-integration.md](docs/app-model-frontend-integration.md).

## Code style

There is no formatter or linter configured yet. Match the code around your change:

- Python: type hints, small functions, docstrings that say why rather than what. `pyrightconfig.json` files exist for `agent/` and `backend/` if your editor uses Pyright.
- The agent keeps its layers apart: `agent/agent/infra` (engines, OS and process access) must not import from `agent/agent/app`.
- TypeScript: `npm run typecheck` in `frontend/`. It currently reports a few known errors in the Monaco editor wrapper; don't add new ones.

## Tests

Honest status: there is no real test suite yet.

Most changes are verified by hand on a running stack. Say in your PR how you checked yours.

## Pull requests

- Keep PRs small and focused: one fix or feature per PR.
- Describe what changed and **how you verified it** (what you ran, what you clicked, screenshots for UI changes).
- Regenerate codegen output if you changed agent models (see above).
- **CLA:** on your first PR the CLA Assistant bot asks you to sign the [Contributor License Agreement](CLA.md). You keep the copyright on your contribution; the CLA gives the maintainer a license to use and relicense it. PRs can be merged only after it is signed.
- By contributing you agree that your contribution is licensed under the project's license, [AGPL-3.0-or-later](LICENSE).

## Security issues

Please don't report vulnerabilities in public issues or PRs. Use GitHub's private vulnerability reporting ([report a vulnerability](https://github.com/fluder/mrgr/security/advisories/new), or **Security → Report a vulnerability** on the repository); see [SECURITY.md](SECURITY.md).
