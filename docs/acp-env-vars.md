# ACP agents: authentication env vars

Generated 2026-11-05 from the [ACP registry](https://cdn.agentclientprotocol.com/registry/v1/latest/registry.json) (44 agents).

ACP removed the `env_var` auth method from the spec (PR #1796, 2026-07), so agents no longer advertise which variables they read. This catalog fills that gap for clients that launch agents themselves (as mrgr does): putting these variables into the agent process env pre-authenticates it without an interactive login.

**Columns**

- **Sufficient**: on its own (plus any non-secret endpoint vars) gives a working ACP session.
- **Other**: credentials that need extra setup, endpoints, selectors and path overrides.
- **Evidence**: `source` = Read from agent source code; `bundle` = Extracted from published npm/binary bundle; `docs` = Official docs/issues only; `unverified` = No reliable public information.
- **Multi**: agent routes to many LLM providers; only providers with credentials become usable (auth is per provider).

Treat `docs` and `unverified` rows as hints and confirm before relying on them.

## Summary

| Agent | Sufficient | Other | Multi | Evidence |
|---|---|---|---|---|
| [Agoragentic](#agoragentic-acp) | `AGORAGENTIC_API_KEY` | — |  | bundle |
| [Amp](#amp-acp) | `AMP_API_KEY` | `AMP_CLI_PATH` |  | source |
| [Auggie CLI](#auggie) | `AUGMENT_SESSION_AUTH` | — |  | bundle |
| [Autohand Code](#autohand) | `AUTOHAND_AI_API_KEY`, `AZURE_OPENAI_KEY` | `AUTOHAND_PROVIDER`, `AUTOHAND_AI_BASE_URL`, `AUTOHAND_AI_PLAN`, `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`, `AZURE_OPENAI_API_VERSION`, `AZURE_TENANT_ID`, `AZURE_CLIENT_ID`, `AZURE_CLIENT_SECRET`, `AWS_REGION`, `AUTOHAND_API_KEY`, `AUTOHAND_HOME`, `AUTOHAND_CONFIG` | yes | source |
| [Bob](#bob) | `BOB_API_KEY`, `BOBSHELL_API_KEY` | `BOB_GATEWAY_URL`, `BOB_WEB_LOGIN_URL`, `OPENROUTER_API_KEY` |  | bundle |
| [Claude Agent](#claude-acp) | `ANTHROPIC_API_KEY`, `CLAUDE_CODE_OAUTH_TOKEN`, `ANTHROPIC_AUTH_TOKEN` | `ANTHROPIC_BASE_URL`, `CLAUDE_CODE_USE_BEDROCK`, `CLAUDE_CODE_USE_VERTEX`, `CLAUDE_CODE_USE_FOUNDRY`, `CLAUDE_CONFIG_DIR`, `NO_BROWSER` |  | source |
| [Cline](#cline) | `CLINE_API_KEY` | `CLINE_PROVIDER`, `CLINE_MODEL`, `CLINE_DIR`, `CLINE_PROVIDER_SETTINGS_PATH` | yes | source |
| [Codebuddy Code](#codebuddy-code) | `CODEBUDDY_API_KEY`, `CODEBUDDY_AUTH_TOKEN` | `CODEBUDDY_INTERNET_ENVIRONMENT`, `CODEBUDDY_BASE_URL`, `CODEBUDDY_MODEL`, `CODEBUDDY_CONFIG_DIR` |  | bundle |
| [Codex](#codex-acp) | — | `CODEX_API_KEY`, `OPENAI_API_KEY`, `DEFAULT_AUTH_REQUEST`, `CODEX_HOME`, `NO_BROWSER` |  | source |
| [Cortex Code](#cortex-code) | — | `SNOWFLAKE_TOKEN`, `SNOWFLAKE_TOKEN_FILE_PATH`, `SNOWFLAKE_PASSWORD`, `SNOWFLAKE_CONNECTIONS_<NAME>_PASSWORD`, `SNOWFLAKE_DEFAULT_CONNECTION_NAME`, `SNOWFLAKE_HOME` |  | bundle |
| [Corust Agent](#corust-agent) | `CORUST_API_KEY` | `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GOOGLE_API_KEY`, `CORUST_HOME` | yes | bundle |
| [crow-cli](#crow-cli) | — | `OPENROUTER_API_KEY`, `CROW_CONFIG_DIR` | yes | source |
| [Cursor](#cursor) | `CURSOR_API_KEY`, `CURSOR_AUTH_TOKEN` | `NO_OPEN_BROWSER` |  | docs |
| [DeepAgents](#deepagents) | `ANTHROPIC_API_KEY` | `OPENAI_API_KEY` | yes | source |
| [Devin](#devin) | `WINDSURF_API_KEY` | `XDG_DATA_HOME`, `DEVIN_MODEL` |  | bundle |
| [DimCode](#dimcode) | — | `DIMCODE_HOME`, `XDG_CONFIG_HOME`, `DIMCODE_OAUTH_MANUAL` | yes | bundle |
| [Dirac](#dirac) | `DIRAC_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `XAI_API_KEY`, `GROQ_API_KEY`, `MISTRAL_API_KEY` | `DIRAC_PROVIDER`, `DIRAC_MODEL`, `DIRAC_BASE_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `GOOGLE_CLOUD_PROJECT`, `OPENAI_API_BASE`, `DIRAC_DIR` | yes | source |
| [Factory Droid](#factory-droid) | `FACTORY_API_KEY` | — |  | bundle |
| [fast-agent](#fast-agent) | `CODEX_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`, `XAI_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `HF_TOKEN`, `COPILOT_GITHUB_TOKEN` | `FAST_AGENT_MODEL`, `CODEX_HOME`, `CODEX_AUTH_JSON_PATH`, `AZURE_API_KEY`, `GENERIC_BASE_URL`, `FAST_AGENT_AUTH_FILE`, `FAST_AGENT_HOME` | yes | source |
| [Gemini CLI](#gemini) | `GEMINI_API_KEY`, `GOOGLE_API_KEY` | `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `GOOGLE_APPLICATION_CREDENTIALS`, `GOOGLE_GENAI_USE_VERTEXAI`, `GOOGLE_GEMINI_BASE_URL` |  | source |
| [GitHub Copilot](#github-copilot-cli) | `COPILOT_GITHUB_TOKEN`, `GH_TOKEN`, `GITHUB_TOKEN` | — |  | docs |
| [GLM Agent](#glm-acp-agent) | `Z_AI_API_KEY` | `ACP_GLM_BASE_URL`, `ACP_GLM_MODEL`, `XDG_CONFIG_HOME` |  | source |
| [Google Antigravity](#antigravity-acp) | — | `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `GOOGLE_CLOUD_PROJECT`, `GOOGLE_CLOUD_LOCATION`, `AGY_GATEWAY_URL`, `AGY_GATEWAY_API_KEY`, `AGY_GATEWAY_HEADERS`, `AGY_ACP_ENABLE_GATEWAY_AUTH`, `GEMINI_HOME`, `AGY_ACP_FORCE_FILE_STORAGE` |  | bundle |
| [goose](#goose) | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `OPENROUTER_API_KEY` | `GOOSE_PROVIDER`, `GOOSE_MODEL`, `GOOSE_DISABLE_KEYRING` | yes | source |
| [Grok Build](#grok-build) | `XAI_API_KEY`, `GROK_CODE_XAI_API_KEY`, `GROK_AUTH` | `GROK_AUTH_PATH`, `GROK_HOME`, `GROK_AUTH_PROVIDER_COMMAND`, `GROK_OIDC_ISSUER`, `GROK_OIDC_CLIENT_ID`, `GROK_MODELS_BASE_URL`, `GROK_CONFIG`, `GROK_DISABLE_API_KEY_AUTH` |  | bundle |
| [Harn](#harn) | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY`, `DEEPSEEK_API_KEY`, `XAI_API_KEY`, `MISTRAL_API_KEY` | `AZURE_OPENAI_API_KEY`, `AZURE_OPENAI_ENDPOINT`, `AWS_ACCESS_KEY_ID`, `VERTEX_AI_ACCESS_TOKEN`, `LOCAL_LLM_BASE_URL`, `HARN_LLM_PROVIDER`, `HARN_LLM_MODEL`, `HARN_DEFAULT_PROVIDER`, `HARN_PROVIDERS_CONFIG` | yes | source |
| [Junie](#junie) | — | `JUNIE_API_KEY`, `JUNIE_ANTHROPIC_API_KEY`, `JUNIE_OPENAI_API_KEY`, `JUNIE_HOME` |  | docs |
| [Kilo](#kilo) | `KILO_API_KEY`, `KILO_AUTH_CONTENT`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `OPENROUTER_API_KEY`, `GOOGLE_GENERATIVE_AI_API_KEY` | `KILO_ORG_ID`, `KILO_CONFIG_CONTENT`, `KILO_CONFIG`, `KILO_CONFIG_DIR`, `XDG_DATA_HOME` | yes | source |
| [Kimchi](#kimchi) | `KIMCHI_API_KEY` | `KIMCHI_REGION`, `KIMCHI_BASE_URL`, `KIMCHI_CODING_AGENT_DIR` |  | source |
| [Kimi CLI](#kimi) | — | `KIMI_API_KEY`, `KIMI_BASE_URL`, `KIMI_MODEL_NAME`, `KIMI_SHARE_DIR` |  | source |
| [Kiro CLI](#kiro) | `KIRO_API_KEY` | `KIRO_HOME` |  | docs |
| [MiniMax Code](#minimax-code) | `MINIMAX_API_KEY`, `MINIMAX_CN_API_KEY` | `ANTHROPIC_API_KEY`, `ANTHROPIC_OAUTH_TOKEN`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `DEEPSEEK_API_KEY`, `MOONSHOT_API_KEY`, `COPILOT_GITHUB_TOKEN`, `AWS_BEARER_TOKEN_BEDROCK`, `MCODE_PROVIDER_API_KEY`, `MAVIS_REGION`, `MINIMAX_DATA_DIR` | yes | bundle |
| [Minion Code](#minion-code) | — | `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `MINION_API_ENDPOINT`, `MINION_ROOT`, `MINION_OAUTH_CALLBACK_PORT` | yes | source |
| [Mistral Vibe](#mistral-vibe) | `MISTRAL_API_KEY` | `VIBE_HOME`, `VIBE_CUSTOM_CONSOLE_URL` |  | source |
| [Nova](#nova) | `ANTHROPIC_API_KEY`, `COMPASS_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `MISTRAL_API_KEY`, `GROK_API_KEY`, `ZAI_API_KEY`, `MINIMAX_API_KEY`, `OLLAMA_API_KEY`, `HF_TOKEN` | `COMPASS_ANTHROPIC_BASE_URL`, `COMPASS_MODEL`, `COMPASS_CONFIG`, `ACP_REQUIRE_AUTH` | yes | bundle |
| [OpenCode](#opencode) | `OPENCODE_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | `OPENCODE_CONFIG_CONTENT` | yes | source |
| [OpenCode V2](#opencode-v2) | `OPENCODE_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | `OPENCODE_CONFIG_CONTENT` | yes | source |
| [pi ACP](#pi-acp) | `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY`, `OPENROUTER_API_KEY`, `MISTRAL_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `AZURE_OPENAI_API_KEY`, `ZAI_API_KEY` | `PI_CODING_AGENT_DIR`, `PI_ACP_PI_COMMAND` | yes | source |
| [Poolside](#poolside) | `POOLSIDE_API_KEY` | `POOLSIDE_STANDALONE_BASE_URL`, `POOLSIDE_STANDALONE_MODEL` |  | docs |
| [Qoder CLI](#qoder) | `QODER_PERSONAL_ACCESS_TOKEN`, `QODER_PAT` | `QODER_CONFIG_DIR`, `NO_BROWSER` |  | bundle |
| [Qwen Code](#qwen-code) | `OPENAI_API_KEY` | `OPENAI_BASE_URL`, `OPENAI_MODEL`, `ANTHROPIC_API_KEY`, `ANTHROPIC_BASE_URL`, `GEMINI_API_KEY` | yes | source |
| [siGit Code](#sigit) | `OPENAI_API_KEY` | `OPENAI_BASE_URL`, `SIGIT_MODEL`, `SIGIT_CONFIG_DIR`, `SIGIT_API_URL`, `SIGIT_CLOUD_URL` |  | source |
| [Stakpak](#stakpak) | `STAKPAK_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY` | `STAKPAK_API_ENDPOINT`, `STAKPAK_PROFILE` | yes | source |
| [VT Code](#vtcode) | `OPENROUTER_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`, `XAI_API_KEY`, `MISTRAL_API_KEY`, `ZAI_API_KEY`, `MOONSHOT_API_KEY`, `MINIMAX_API_KEY`, `HF_TOKEN` | `OPENAI_BASE_URL`, `VTCODE_PROVIDER`, `VTCODE_HOME`, `VTCODE_CONFIG`, `VTCODE_DISABLE_KEYRING` | yes | source |

## Shared credential variables

Credential variables read by more than one agent, so one vault entry covers several agents.

| Variable | Agents |
|---|---|
| `ANTHROPIC_API_KEY` | 17: Claude Agent, Corust Agent, DeepAgents, Dirac, fast-agent, goose, Harn, Kilo, MiniMax Code, Minion Code, Nova, OpenCode, OpenCode V2, pi ACP, Qwen Code, Stakpak, VT Code |
| `OPENAI_API_KEY` | 17: Codex, Corust Agent, DeepAgents, Dirac, fast-agent, goose, Harn, Kilo, MiniMax Code, Minion Code, OpenCode, OpenCode V2, pi ACP, Qwen Code, siGit Code, Stakpak, VT Code |
| `OPENROUTER_API_KEY` | 14: Bob, crow-cli, Dirac, fast-agent, goose, Harn, Kilo, MiniMax Code, Minion Code, OpenCode, OpenCode V2, pi ACP, Stakpak, VT Code |
| `GEMINI_API_KEY` | 12: Dirac, Gemini CLI, Google Antigravity, Harn, MiniMax Code, Nova, OpenCode, OpenCode V2, pi ACP, Qwen Code, Stakpak, VT Code |
| `DEEPSEEK_API_KEY` | 7: Dirac, fast-agent, Harn, MiniMax Code, Nova, pi ACP, VT Code |
| `MISTRAL_API_KEY` | 6: Dirac, Harn, Mistral Vibe, Nova, pi ACP, VT Code |
| `XAI_API_KEY` | 6: Dirac, fast-agent, Grok Build, Harn, pi ACP, VT Code |
| `GOOGLE_API_KEY` | 5: Corust Agent, fast-agent, Gemini CLI, Google Antigravity, goose |
| `GROQ_API_KEY` | 4: Dirac, fast-agent, Harn, pi ACP |
| `COPILOT_GITHUB_TOKEN` | 3: fast-agent, GitHub Copilot, MiniMax Code |
| `HF_TOKEN` | 3: fast-agent, Nova, VT Code |
| `MINIMAX_API_KEY` | 3: MiniMax Code, Nova, VT Code |
| `ZAI_API_KEY` | 3: Nova, pi ACP, VT Code |
| `AWS_ACCESS_KEY_ID` | 2: Dirac, Harn |
| `AZURE_OPENAI_API_KEY` | 2: Harn, pi ACP |
| `CODEX_API_KEY` | 2: Codex, fast-agent |
| `MOONSHOT_API_KEY` | 2: MiniMax Code, VT Code |
| `OPENCODE_API_KEY` | 2: OpenCode, OpenCode V2 |

## Per agent

<a id="agoragentic-acp"></a>
### Agoragentic

`agoragentic-acp` · v1.3.0 · npx · evidence: **bundle** · [repo](https://github.com/rhein1/agoragentic-integrations)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `AGORAGENTIC_API_KEY` | api_key | yes | yes |  | Agoragentic marketplace key (amk_...); sent as Bearer to agoragentic.com |

Notes: Registry pins legacy agoragentic-mcp@1.3.0 relay: with key set, authMethods is empty; without it, only a few tools work. Repo HEAD (2.x, unpublished) is fail-closed and adds AGORAGENTIC_BASE_URL/AGORAGENTIC_MCP_URL. No LLM; tool marketplace only.

Refs: npm agoragentic-mcp@1.3.0 package/mcp-server.js:43,698; https://github.com/rhein1/agoragentic-integrations/blob/main/acp/README.md; mcp/mcp-server.js:9-10

<a id="amp-acp"></a>
### Amp

`amp-acp` · v0.12.0 · binary · evidence: **source** · [repo](https://github.com/tao12345666333/amp-acp)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `AMP_API_KEY` | api_key | yes | yes |  | Amp API key |
| `AMP_CLI_PATH` | path |  |  |  | Path to amp binary |

Credential files: `~/.config/amp-acp/credentials.json`

Notes: Stored key loaded only at startup: respawn after --setup. Auth errors on prompt only.

Refs: https://github.com/tao12345666333/amp-acp src/server.ts

<a id="auggie"></a>
### Auggie CLI

`auggie` · v0.37.0 · npx · evidence: **bundle** · [repo](https://github.com/augmentcode/auggie)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `AUGMENT_SESSION_AUTH` | token | yes | yes |  | Session JSON {accessToken, tenantURL, scopes} |

Credential files: `~/.augment/session.json`

Notes: AUGMENT_API_TOKEN/AUGMENT_API_URL deprecated as inputs.

Refs: npm @augmentcode/auggie@0.37.0 augment.mjs; https://github.com/augmentcode/auggie CHANGELOG.md

<a id="autohand"></a>
### Autohand Code

`autohand` · v0.9.10 · binary · evidence: **source** · [repo](https://github.com/autohandai/code-cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `AUTOHAND_PROVIDER` | selector |  |  |  | Overrides config provider (autohandai, openrouter, anthropic, openai, azure, bedrock...) |
| `AUTOHAND_AI_API_KEY` | api_key | yes | yes | autohandai | Autohand AI inference API key (provider autohandai) |
| `AUTOHAND_AI_BASE_URL` | endpoint |  |  | autohandai | Autohand AI inference base URL |
| `AUTOHAND_AI_PLAN` | selector |  |  | autohandai | cloud or local Autohand AI plan |
| `AZURE_OPENAI_KEY` | api_key | yes | yes | azure | Azure OpenAI key (with AUTOHAND_PROVIDER=azure) |
| `AZURE_OPENAI_ENDPOINT` | endpoint |  |  | azure | Azure OpenAI endpoint URL |
| `AZURE_OPENAI_DEPLOYMENT` | endpoint |  |  | azure | Azure deployment name |
| `AZURE_OPENAI_API_VERSION` | endpoint |  |  | azure | Azure OpenAI API version |
| `AZURE_TENANT_ID` | endpoint |  |  | azure | Entra tenant for Azure client-credential auth |
| `AZURE_CLIENT_ID` | endpoint |  |  | azure | Entra app client id |
| `AZURE_CLIENT_SECRET` | token | yes |  | azure | Entra app client secret |
| `AWS_REGION` | endpoint |  |  | bedrock | Bedrock region (also AWS_DEFAULT_REGION); only if bedrock block in config |
| `AUTOHAND_API_KEY` | token | yes |  |  | Autohand account token; only read in --bare mode |
| `AUTOHAND_HOME` | path |  |  |  | Relocates ~/.autohand (config.json with auth token and provider keys) |
| `AUTOHAND_CONFIG` | path |  |  |  | Explicit config file path |

Credential files: `~/.autohand/config.json`

Notes: ACP mode skips login gate; authenticate() passes if config auth.token or <provider>.apiKey exists. OpenRouter/Anthropic/OpenAI etc. keys come only from config file, not env. Autohand inference can be disabled by AUTOHAND_INFERENCE_ENABLED.

Refs: src/config.ts:1262-1360; src/modes/acp/adapter.ts:114,678-697; src/auth/ensureAuth.ts:97-150; src/constants.ts:41-73; src/featureFlags.ts:26-38

<a id="bob"></a>
### Bob

`bob` · v2.0.9 · npx · evidence: **bundle** · [repo](https://bob.ibm.com)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `BOB_API_KEY` | api_key | yes | yes | harness | IBM Bob API key; skips SSO login |
| `BOBSHELL_API_KEY` | api_key | yes | yes | harness | Legacy alias of BOB_API_KEY; error if both differ |
| `BOB_GATEWAY_URL` | endpoint |  |  |  | Overrides Bob gateway URL |
| `BOB_WEB_LOGIN_URL` | endpoint |  |  |  | Overrides SSO web login URL |
| `OPENROUTER_API_KEY` | api_key | yes |  | openrouter | Used when settings provider is openrouter |

Credential files: `~/.bob/settings/auth-secrets.json`, `~/.bob/settings/settings.json`

Notes: Without key, SSO via browser; headless login URL logged to stderr. Non-form clients must pass --accept-license once or sessions are rejected. Provider choice (harness/openrouter) comes from settings, not env.

Refs: npm @ibm/bob@2.0.9 package/ACP.md; package/README.md; package/dist/bob.js (Aua, Bol, Fol, Q0e)

<a id="claude-acp"></a>
### Claude Agent

`claude-acp` · v0.100.0 · npx · evidence: **source** · [repo](https://github.com/agentclientprotocol/claude-agent-acp)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `ANTHROPIC_API_KEY` | api_key | yes | yes |  | Anthropic Console API key |
| `CLAUDE_CODE_OAUTH_TOKEN` | token | yes | yes |  | Subscription token from `claude setup-token` |
| `ANTHROPIC_AUTH_TOKEN` | token | yes | yes |  | Bearer token, typically for gateways/proxies |
| `ANTHROPIC_BASE_URL` | endpoint |  |  |  | Custom API / gateway base URL |
| `CLAUDE_CODE_USE_BEDROCK` | selector |  |  |  | Use Amazon Bedrock (with AWS credentials) |
| `CLAUDE_CODE_USE_VERTEX` | selector |  |  |  | Use Google Vertex AI (with ADC) |
| `CLAUDE_CODE_USE_FOUNDRY` | selector |  |  |  | Use Microsoft Foundry |
| `CLAUDE_CONFIG_DIR` | path |  |  |  | Relocates ~/.claude config and credentials |
| `NO_BROWSER` | selector |  |  |  | Forces remote-style terminal login method |

Credential files: `~/.claude/.credentials.json`

Notes: Terminal login otherwise. Auth errors surface on session/prompt, not session/new.

Refs: https://github.com/agentclientprotocol/claude-agent-acp src/auth-status.ts

<a id="cline"></a>
### Cline

`cline` · v3.0.74 · npx · evidence: **source** · [repo](https://github.com/cline/cline)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `CLINE_API_KEY` | api_key | yes | yes |  | Cline key; skips auth check |
| `CLINE_PROVIDER` | selector |  |  |  | Provider id |
| `CLINE_MODEL` | selector |  |  |  | Model id |
| `CLINE_DIR` | path |  |  |  | Relocates ~/.cline |
| `CLINE_PROVIDER_SETTINGS_PATH` | path |  |  |  | Path to providers.json |

Credential files: `~/.cline/data/settings/providers.json`

Notes: Device-code login prints URL/code only to stderr.

Refs: https://github.com/cline/cline apps/cli/src/acp/auth.ts

<a id="codebuddy-code"></a>
### Codebuddy Code

`codebuddy-code` · v2.180.0 · npx · evidence: **bundle** · [repo](https://www.codebuddy.cn/cli/)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `CODEBUDDY_API_KEY` | api_key | yes | yes |  | CodeBuddy (or third-party via BASE_URL) model API key |
| `CODEBUDDY_AUTH_TOKEN` | token | yes | yes |  | Platform bearer token; highest priority over apiKeyHelper and API key |
| `CODEBUDDY_INTERNET_ENVIRONMENT` | endpoint |  |  |  | Unset=international, internal=China, ioa=iOA; must match key |
| `CODEBUDDY_BASE_URL` | endpoint |  |  |  | Override model endpoint (e.g. Anthropic-compatible third-party) |
| `CODEBUDDY_MODEL` | selector |  |  |  | Default main model, used with custom BASE_URL |
| `CODEBUDDY_CONFIG_DIR` | path |  |  |  | Relocates config/data dir (~/.codebuddy) |

Credential files: `~/.codebuddy/.credentials.json`, `OS keychain`

Notes: Docs require CODEBUDDY_INTERNET_ENVIRONMENT to match edition when using API key. Env vars can also be set in settings.json env field. apiKeyHelper script alternative (TTL via CODEBUDDY_CODE_API_KEY_HELPER_TTL_MS).

Refs: npm @tencent-ai/codebuddy-code@2.180.0 dist/web-ui/docs/en%2Fcli%2Fenv-vars.md; dist/web-ui/docs/en%2Fcli%2Facp.md; dist/web-ui/docs/en%2Fcli%2Fiam.md

<a id="codex-acp"></a>
### Codex

`codex-acp` · v2.5.0 · npx · evidence: **source** · [repo](https://github.com/agentclientprotocol/codex-acp)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `CODEX_API_KEY` | api_key | yes |  |  | OpenAI key used by api-key method |
| `OPENAI_API_KEY` | api_key | yes |  |  | Fallback key for api-key method |
| `DEFAULT_AUTH_REQUEST` | selector |  |  |  | e.g. {"methodId":"api-key"}; auto-auth when login needed |
| `CODEX_HOME` | path |  |  |  | Relocates ~/.codex (auth.json) |
| `NO_BROWSER` | selector |  |  |  | Hides browser ChatGPT login method |

Credential files: `~/.codex/auth.json`

Notes: Key vars only take effect via authenticate(api-key); set DEFAULT_AUTH_REQUEST for headless auto-auth.

Refs: https://github.com/agentclientprotocol/codex-acp src/CodexAcpClient.ts

<a id="cortex-code"></a>
### Cortex Code

`cortex-code` · v1.0.73 · binary · evidence: **bundle** · [repo](https://docs.snowflake.com/en/user-guide/cortex-code/cortex-code)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `SNOWFLAKE_TOKEN` | token | yes |  |  | PAT/OAuth token when connection authenticator is PROGRAMMATIC_ACCESS_TOKEN/OAUTH |
| `SNOWFLAKE_TOKEN_FILE_PATH` | path |  |  |  | File containing PAT/OAuth token |
| `SNOWFLAKE_PASSWORD` | token | yes |  |  | Password fallback for the connection |
| `SNOWFLAKE_CONNECTIONS_<NAME>_PASSWORD` | token | yes |  |  | Per-connection password override |
| `SNOWFLAKE_DEFAULT_CONNECTION_NAME` | selector |  |  |  | Default connection name in connections.toml |
| `SNOWFLAKE_HOME` | path |  |  |  | Relocates ~/.snowflake (connections.toml, cortex dir) |

Credential files: `~/.snowflake/connections.toml`, `~/.snowflake/cortex/cache/credential_cache/`

Notes: ACP mode never prompts; needs a connection in connections.toml (or cortex auth login) chosen by -c or cortexAgentConnectionName. Env only overrides secrets. Exits before ACP if connection fails. Needs CORTEX_USER role; no trial accounts.

Refs: https://docs.snowflake.com/en/user-guide/cortex-code/cortex-code-acp; https://docs.snowflake.com/en/user-guide/cortex-code/cortex-code-cli; coco-1.0.73 linux-amd64 cortex binary strings

<a id="corust-agent"></a>
### Corust Agent

`corust-agent` · v0.6.0 · binary · evidence: **bundle** · [repo](https://github.com/Corust-ai/corust-agent-release)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `CORUST_API_KEY` | api_key | yes | yes | corust | Corust gateway API key; alternative to browser OAuth |
| `OPENAI_API_KEY` | api_key | yes |  | openai | Listed by auth resolver for openai provider; usage unconfirmed |
| `ANTHROPIC_API_KEY` | api_key | yes |  | anthropic | Listed by auth resolver for anthropic provider; usage unconfirmed |
| `GOOGLE_API_KEY` | api_key | yes |  | gemini | Listed by auth resolver for gemini provider; usage unconfirmed |
| `CORUST_HOME` | path |  |  |  | Absolute base dir for config/keyfile (default ~/.corust-agent) |

Credential files: `~/.corust-agent/ (keyfile; exact name unconfirmed)`

Notes: Closed Rust binary; inferred from strings only. ACP auth methods: CORUST_API_KEY and 'Login via browser' OAuth (localhost callback, poor headless). BYOK provider key wiring not verified.

Refs: https://github.com/Corust-ai/corust-agent-release/releases/download/v0.6.0/agent-linux-x64.tar.gz (strings: acp/src/auth.rs, corust_core/src/llm/client.rs)

<a id="crow-cli"></a>
### crow-cli

`crow-cli` · v0.1.49 · binary · evidence: **source** · [repo](https://github.com/crow-cli/crow-cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `OPENROUTER_API_KEY` | api_key | yes |  | openrouter | Example only; referenced as ${VAR} in config.yaml providers |
| `CROW_CONFIG_DIR` | path |  |  |  | Config dir for subagents only; acp uses --config-dir |

Credential files: `~/.agents/crow/config.yaml`, `~/.agents/crow/.env`

Notes: No hardcoded auth env vars: providers (OpenAI-compatible base_url+api_key) defined in config.yaml with arbitrary ${VAR} interpolation from env/.env. 'crow-cli init' reads LLM_<P>_API_KEY+LLM_<P>_BASE_URL to generate config; acp does not.

Refs: README.md#configuration; src/crow_cli/config/config.py:68,411-446; src/crow_cli/cli/init_cmd.py:208-245; src/crow_cli/client/subagent.py:72-75

<a id="cursor"></a>
### Cursor

`cursor` · v2026.10.22 · binary · evidence: **docs** · [repo](https://cursor.com/docs/cli/acp)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `CURSOR_API_KEY` | api_key | yes | yes |  | Cursor API key |
| `CURSOR_AUTH_TOKEN` | token | yes | yes |  | Cursor auth token |
| `NO_OPEN_BROWSER` | selector |  |  |  | `agent login` prints URL instead of opening browser |

Notes: Closed source; credential path undocumented.

Refs: https://cursor.com/docs/cli/reference/authentication

<a id="deepagents"></a>
### DeepAgents

`deepagents` · v0.1.7 · npx · evidence: **source** · [repo](https://github.com/langchain-ai/deepagentsjs)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key; default model claude-sonnet-4-5 |
| `OPENAI_API_KEY` | api_key | yes |  | openai | OpenAI key; needs --model openai:<model> |

Notes: Advertises env_var authMethods for both keys. Model string resolved via LangChain initChatModel; @langchain/anthropic/openai not in npx dependency tree (0.1.7), may fail to load. Registry pins 0.1.7; repo is 0.1.39.

Refs: libs/acp/src/server.ts:75-90; libs/acp/src/cli.ts:180-195; npm deepagents-acp@0.1.7 dist/cli.js:427-435; npm deepagents@1.8.8 dist/index.js:2556

<a id="devin"></a>
### Devin

`devin` · v3000.11.234 · binary · evidence: **bundle** · [repo](https://github.com/CognitionAI/devin-cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `WINDSURF_API_KEY` | api_key | yes | yes |  | Devin/Windsurf API key read by `devin acp`; else stored login used |
| `XDG_DATA_HOME` | path |  |  |  | Relocates credentials.toml to $XDG_DATA_HOME/devin/ |
| `DEVIN_MODEL` | selector |  |  |  | Default model for every new ACP session |

Credential files: `~/.local/share/devin/credentials.toml`, `%APPDATA%\devin\credentials.toml`

Notes: Closed source; bundled docs say ACP reads WINDSURF_API_KEY, else `devin auth login` creds, or ACP authenticate. A changelog entry says ACP requires host-provided creds over local CLI creds. Account-based billing; no BYO provider keys.

Refs: npm devin@3000.11.234-linux-x64: share/devin/docs/reference/commands.mdx (devin acp); share/devin/docs/acp/jetbrains.mdx; share/man/man1/devin-acp.1; share/devin/docs/changelog/stable.mdx; https://docs.devin.ai/cli/enterprise/devin-auth

<a id="dimcode"></a>
### DimCode

`dimcode` · v0.5.24 · npx · evidence: **bundle** · [repo](https://dimagent.cn/)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `DIMCODE_HOME` | path |  |  |  | Overrides data/auth dir (default ~/.dimcode/v2) |
| `XDG_CONFIG_HOME` | path |  |  |  | If set, home becomes $XDG_CONFIG_HOME/.dimcode/v2 |
| `DIMCODE_OAUTH_MANUAL` | selector |  |  |  | =1 suppresses browser launch during OAuth login (headless) |

Credential files: `~/.dimcode/v2/providers.json`, `~/.dimcode/v2/auth.json`, `~/.dimcode/v2/dimcode.sqlite`

Notes: ACP auth state comes only from providers configured via `dim provider add --api-key` or OAuth login; no env-var auth path found. Bundled ai-sdk env fallbacks (OPENAI_API_KEY etc.) unreachable without a configured provider. Terminal auth: `dimcode acp --auth-setup`.

Refs: npm dimcode@0.5.24 README.md; npm dimcode-linux-x64@0.5.24 bin/dimcode (getAcpAuthMethods, readAcpAuthState, resolveDimcodeHome, getOAuthHomeDir)

<a id="dirac"></a>
### Dirac

`dirac` · v0.5.24 · npx · evidence: **source** · [repo](https://github.com/dirac-run/dirac)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `DIRAC_PROVIDER` | selector |  |  |  | Explicit provider ID (deepseek, anthropic, openrouter...) |
| `DIRAC_API_KEY` | api_key | yes | yes |  | API key for the DIRAC_PROVIDER provider |
| `DIRAC_MODEL` | selector |  |  |  | Exact model ID for DIRAC_PROVIDER |
| `DIRAC_BASE_URL` | endpoint |  |  |  | Optional custom endpoint for DIRAC_PROVIDER |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key; auto-selects anthropic |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key; auto-selects openai-native |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `GEMINI_API_KEY` | api_key | yes | yes | gemini | Google Gemini key |
| `DEEPSEEK_API_KEY` | api_key | yes | yes | deepseek | DeepSeek key |
| `XAI_API_KEY` | api_key | yes | yes | xai | xAI key |
| `GROQ_API_KEY` | api_key | yes | yes | groq | Groq key |
| `MISTRAL_API_KEY` | api_key | yes | yes | mistral | Mistral key |
| `AWS_ACCESS_KEY_ID` | api_key | yes |  | bedrock | Bedrock access key; with AWS_SECRET_ACCESS_KEY, AWS_REGION |
| `AWS_SECRET_ACCESS_KEY` | api_key | yes |  | bedrock | Bedrock secret key |
| `GOOGLE_CLOUD_PROJECT` | endpoint |  |  | vertex | Vertex project; selects vertex provider |
| `OPENAI_API_BASE` | endpoint |  |  | openai | OpenAI-compatible base URL |
| `DIRAC_DIR` | path |  |  |  | Dirac home (default ~/.dirac); same as --config |

Credential files: `~/.dirac/data/secrets.json`

Notes: Advertises ACP env_var auth method (DIRAC_PROVIDER/MODEL/API_KEY/BASE_URL). +~17 more provider keys (HF_TOKEN, ZAI, MOONSHOT, MINIMAX, CEREBRAS, AI_GATEWAY, QWEN, TOGETHER, FIREWORKS, NEBIUS...). DIRAC_* override persisted defaults. ChatGPT OAuth also offered.

Refs: src/shared/storage/env-config.ts; cli/src/agent/AcpAuthenticationManager.ts; cli/src/agent/DiracAgent.ts; cli/README.md; cli/src/utils/path.ts

<a id="factory-droid"></a>
### Factory Droid

`factory-droid` · v1.4.1 · npx · evidence: **bundle** · [repo](https://factory.ai/product/cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `FACTORY_API_KEY` | api_key | yes | yes |  | Factory fk- key |

Credential files: `~/.factory/ (unverified)`, `OS keychain`

Notes: Device-code via URL elicitation or code in auth_required message otherwise.

Refs: https://docs.factory.com/droid-cli/cli-reference.md

<a id="fast-agent"></a>
### fast-agent

`fast-agent` · v0.10.1 · uvx · evidence: **source** · [repo](https://github.com/evalstate/fast-agent)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `FAST_AGENT_MODEL` | selector |  |  |  | Default model; registry sets codexplan (codexresponses provider) |
| `CODEX_API_KEY` | token | yes | yes | codexresponses | Codex Responses credential for codexplan; alt to Codex OAuth |
| `CODEX_HOME` | path |  |  | codexresponses | Locates Codex CLI auth.json reused for codexplan |
| `CODEX_AUTH_JSON_PATH` | path |  |  | codexresponses | Explicit path to Codex CLI auth.json |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key (with FAST_AGENT_MODEL anthropic model) |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key (also used by responses provider) |
| `GOOGLE_API_KEY` | api_key | yes | yes | google | Google key (<PROVIDER>_API_KEY convention) |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `XAI_API_KEY` | api_key | yes | yes | xai | xAI key |
| `DEEPSEEK_API_KEY` | api_key | yes | yes | deepseek | DeepSeek key |
| `GROQ_API_KEY` | api_key | yes | yes | groq | Groq key |
| `HF_TOKEN` | token | yes | yes | hf | Hugging Face token for hf provider |
| `COPILOT_GITHUB_TOKEN` | token | yes | yes | copilot | GitHub token for Copilot provider |
| `AZURE_API_KEY` | api_key | yes |  | azure | Azure key; endpoint/deployment from config |
| `GENERIC_BASE_URL` | endpoint |  |  | generic | Generic (Ollama-compatible) base URL |
| `FAST_AGENT_AUTH_FILE` | path |  |  |  | Overrides provider OAuth credential file |
| `FAST_AGENT_HOME` | path |  |  |  | fast-agent home/config root |

Credential files: `~/.fast-agent/auth.json`, `OS keyring service fast-agent-provider-auth`, `~/.codex/auth.json (read-only)`, `fastagent.secrets.yaml`

Notes: Key env name = <PROVIDER>_API_KEY unless mapped (hf->HF_TOKEN, codexresponses->CODEX_API_KEY, metaai->META_AI_API_KEY). Registry default codexplan needs Codex OAuth or CODEX_API_KEY; override FAST_AGENT_MODEL for other providers. +more (ZAI, MOONSHOT, ALIYUN, BEDROCK via AWS chain, Vertex).

Refs: src/fast_agent/llm/provider_key_manager.py; src/fast_agent/llm/provider_types.py; src/fast_agent/llm/provider/openai/codex_oauth.py; src/fast_agent/auth/credentials.py; src/fast_agent/llm/provider/copilot/oauth.py; src/fast_agent/llm/model_aliases.py

<a id="gemini"></a>
### Gemini CLI

`gemini` · v0.67.0 · npx · evidence: **source** · [repo](https://github.com/google-gemini/gemini-cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `GEMINI_API_KEY` | api_key | yes | yes |  | Gemini API key; default when no auth type saved |
| `GOOGLE_API_KEY` | api_key | yes | yes |  | Vertex AI express-mode key |
| `GOOGLE_CLOUD_PROJECT` | endpoint |  |  |  | Vertex AI project (with ADC) |
| `GOOGLE_CLOUD_LOCATION` | endpoint |  |  |  | Vertex AI region |
| `GOOGLE_APPLICATION_CREDENTIALS` | path |  |  |  | Service-account JSON for Vertex ADC |
| `GOOGLE_GENAI_USE_VERTEXAI` | selector |  |  |  | Use Vertex AI |
| `GOOGLE_GEMINI_BASE_URL` | endpoint |  |  |  | Custom endpoint (gateway) |

Credential files: `~/.gemini/oauth_creds.json`, `~/.gemini/settings.json`

Notes: OAuth over ACP on headless hosts is unreliable (stdin fallback); use API key or Vertex.

Refs: https://github.com/google-gemini/gemini-cli packages/cli/src/acp/

<a id="github-copilot-cli"></a>
### GitHub Copilot

`github-copilot-cli` · v1.0.105 · npx · evidence: **docs** · [repo](https://github.com/github/copilot-cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `COPILOT_GITHUB_TOKEN` | token | yes | yes |  | Fine-grained PAT with Copilot Requests (highest priority) |
| `GH_TOKEN` | token | yes | yes |  | GitHub token fallback |
| `GITHUB_TOKEN` | token | yes | yes |  | GitHub token fallback |

Credential files: `~/.copilot/config.json`, `OS keychain (copilot-cli)`

Notes: Classic ghp_ PATs unsupported. Older versions need respawn after login. BYOK COPILOT_PROVIDER_* accepted since 1.0.76.

Refs: https://docs.github.com/en/copilot/how-tos/copilot-cli/set-up-copilot-cli/authenticate-copilot-cli

<a id="glm-acp-agent"></a>
### GLM Agent

`glm-acp-agent` · v1.17.0 · npx · evidence: **source** · [repo](https://github.com/stefandevo/glm-acp-agent)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `Z_AI_API_KEY` | api_key | yes | yes |  | Z.AI GLM Coding Plan API key; wins over credentials file |
| `ACP_GLM_BASE_URL` | endpoint |  |  |  | API base (default https://api.z.ai/api/coding/paas/v4) |
| `ACP_GLM_MODEL` | selector |  |  |  | Default GLM model for new sessions |
| `XDG_CONFIG_HOME` | path |  |  |  | Relocates credentials.json directory |

Credential files: `~/.config/glm-acp-agent/credentials.json`

Notes: Single-provider (Z.AI). `glm-acp-agent --setup` writes key file (0600). Key also forwarded to Vision MCP child as Z_AI_API_KEY.

Refs: README.md; src/

<a id="antigravity-acp"></a>
### Google Antigravity

`antigravity-acp` · v1.4.5 · binary · evidence: **bundle** · [repo](https://antigravity.google/docs/ide/extensions)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `GEMINI_API_KEY` | api_key | yes |  | gemini | Gemini API key; used only when auth.type=gemini-api-key or authenticate selects it |
| `GOOGLE_API_KEY` | api_key | yes |  | vertex | Agent Platform (Vertex express) key for auth.type agent-platform/vertex-ai |
| `GOOGLE_CLOUD_PROJECT` | endpoint |  |  | vertex | Vertex project for ADC flow (with GOOGLE_CLOUD_LOCATION) |
| `GOOGLE_CLOUD_LOCATION` | endpoint |  |  | vertex | Vertex location for ADC flow |
| `AGY_GATEWAY_URL` | endpoint |  |  | gateway | Custom AI API gateway URL (auth.type=gateway) |
| `AGY_GATEWAY_API_KEY` | api_key | yes |  | gateway | API key for custom AI API gateway |
| `AGY_GATEWAY_HEADERS` | token | yes |  | gateway | Extra headers sent to custom gateway |
| `AGY_ACP_ENABLE_GATEWAY_AUTH` | selector |  |  | gateway | Truthy value advertises/accepts the gateway auth method |
| `GEMINI_HOME` | path |  |  |  | Replaces ~/.gemini (settings, OAuth tokens under antigravity-acp/) |
| `AGY_ACP_FORCE_FILE_STORAGE` | path |  |  |  | Store OAuth creds in file instead of OS keychain (headless) |

Credential files: `~/.gemini/antigravity-acp/acp_token.json`, `~/.gemini/antigravity-acp/acp_business_token.json`, `~/.gemini/antigravity-acp/settings.json`

Notes: Env no longer selects auth (AGY_ACP_ENABLE_OAUTH removed): needs settings.json auth.type or client authenticate(methodId), then key read from env. Methods: oauth-personal, oauth-business, gemini-api-key, agent-platform, gateway. Bundle includes Python sources.

Refs: agy_acp_server.par: acp_server/server.py:691-712,885-960,3166; acp_server/paths.py; acp_server/gateway/admin_settings.py:73-75; acp_server/oauth/credential_store.py:42

<a id="goose"></a>
### goose

`goose` · v1.57.0 · binary · evidence: **source** · [repo](https://github.com/block/goose)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `GOOSE_PROVIDER` | selector |  |  |  | Provider id (anthropic, openai, ...) |
| `GOOSE_MODEL` | selector |  |  |  | Model id |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key |
| `GOOGLE_API_KEY` | api_key | yes | yes | google | Google key |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `GOOSE_DISABLE_KEYRING` | selector |  |  |  | Store secrets in secrets.yaml instead of keyring |

Credential files: `~/.config/goose/config.yaml`, `~/.config/goose/secrets.yaml`, `OS keyring`

Notes: Any config key can be overridden by uppercase env var. Needs GOOSE_PROVIDER + key; unconfigured -> internal error, not auth_required.

Refs: https://github.com/block/goose crates/goose/src/config/base.rs

<a id="grok-build"></a>
### Grok Build

`grok-build` · v1.0.77 · npx · evidence: **bundle** · [repo](https://x.ai/cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `XAI_API_KEY` | api_key | yes | yes |  | xAI console API key; `grok agent stdio` accepts API-key access |
| `GROK_CODE_XAI_API_KEY` | api_key | yes | yes |  | Legacy alias for XAI_API_KEY |
| `GROK_AUTH` | token | yes | yes |  | Inline auth JSON overriding auth.json |
| `GROK_AUTH_PATH` | path |  |  |  | Alternate auth.json file path |
| `GROK_HOME` | path |  |  |  | Config/credential dir (default ~/.grok) |
| `GROK_AUTH_PROVIDER_COMMAND` | token |  |  |  | External binary minting bearer tokens (enterprise) |
| `GROK_OIDC_ISSUER` | endpoint |  |  |  | Enterprise OIDC issuer URL |
| `GROK_OIDC_CLIENT_ID` | endpoint |  |  |  | Enterprise OIDC client ID |
| `GROK_MODELS_BASE_URL` | endpoint |  |  |  | Custom inference gateway base URL (with XAI_API_KEY) |
| `GROK_CONFIG` | selector |  |  |  | Inline JSON config overlay for ACP clients |
| `GROK_DISABLE_API_KEY_AUTH` | selector |  |  |  | Refuses API-key auth (enterprise lock) |

Credential files: `~/.grok/auth.json`

Notes: Closed source; data from docs embedded in binary. Headless -p mode needs grok.com session, but `grok agent stdio` accepts XAI_API_KEY. Custom models may use per-model env_key. GROK_AUTH JSON format undocumented.

Refs: npm @xai-official/grok@1.0.77 README.md; npm @xai-official/grok-linux-x64@1.0.77 bin/grok.br (embedded docs: env vars, Credential Resolution, GROK_CONFIG); https://docs.x.ai/build/overview

<a id="harn"></a>
### Harn

`harn` · v0.10.187 · binary · evidence: **source** · [repo](https://github.com/burin-labs/harn)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key; default fallback provider |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key |
| `GEMINI_API_KEY` | api_key | yes | yes | gemini | Gemini key (or GOOGLE_API_KEY) |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `GROQ_API_KEY` | api_key | yes | yes | groq | Groq key |
| `DEEPSEEK_API_KEY` | api_key | yes | yes | deepseek | DeepSeek key |
| `XAI_API_KEY` | api_key | yes | yes | xai | xAI key |
| `MISTRAL_API_KEY` | api_key | yes | yes | mistral | Mistral key |
| `AZURE_OPENAI_API_KEY` | api_key | yes |  | azure_openai | Azure OpenAI key; needs AZURE_OPENAI_ENDPOINT |
| `AZURE_OPENAI_ENDPOINT` | endpoint |  |  | azure_openai | Azure OpenAI endpoint |
| `AWS_ACCESS_KEY_ID` | api_key | yes |  | bedrock | Bedrock via AWS credential chain (or AWS_PROFILE) |
| `VERTEX_AI_ACCESS_TOKEN` | token | yes |  | vertex | Vertex bearer token |
| `LOCAL_LLM_BASE_URL` | endpoint |  |  | local | Local OpenAI-compatible server; with HARN_LLM_MODEL |
| `HARN_LLM_PROVIDER` | selector |  |  |  | Forces ACP session provider |
| `HARN_LLM_MODEL` | selector |  |  |  | Model for ACP sessions; can imply provider |
| `HARN_DEFAULT_PROVIDER` | selector |  |  |  | Default provider when HARN_LLM_PROVIDER unset |
| `HARN_PROVIDERS_CONFIG` | path |  |  |  | Alternate providers.toml path |

Credential files: `~/.config/harn/providers.toml (config, not secrets)`, `OS keyring via harn-secret:// refs`

Notes: 45 catalog providers (+~30 more keys: COHERE, TOGETHER_AI, CEREBRAS, FIREWORKS, DASHSCOPE, ZAI, MOONSHOT, HF_TOKEN...). Auto-selects a credentialed provider, falls back to anthropic. ACP authMethods is local 'none' unless --api-key; env keys may hold harn-secret:// refs.

Refs: crates/harn-vm/src/llm/catalog_sources/10-providers/all.toml; crates/harn-serve/src/adapters/acp/schema.rs; crates/harn-vm/src/llm_config/taxonomy.rs; crates/harn-serve/src/auth.rs; crates/harn-cli/src/provider_bootstrap.rs; docs/src/provider-setup.md

<a id="junie"></a>
### Junie

`junie` · v3959.5.0 · binary · evidence: **docs** · [repo](https://github.com/JetBrains/junie-acp-release)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `JUNIE_API_KEY` | api_key | yes |  |  | Junie API key (reportedly ignored in ACP mode) |
| `JUNIE_ANTHROPIC_API_KEY` | api_key | yes |  | anthropic | BYO Anthropic key |
| `JUNIE_OPENAI_API_KEY` | api_key | yes |  | openai | BYO OpenAI key |
| `JUNIE_HOME` | path |  |  |  | Relocates ~/.junie |

Credential files: `~/.junie/`

Notes: Disputed whether env auth works in ACP mode; authenticate may be required. Untested.

Refs: https://junie.jetbrains.com/docs/environment-variables.html; https://github.com/getpaseo/paseo/issues/477

<a id="kilo"></a>
### Kilo

`kilo` · v7.8.18 · binary, npx · evidence: **source** · [repo](https://github.com/Kilo-Org/kilocode)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `KILO_API_KEY` | api_key | yes | yes | kilo | Kilo gateway API key (kilo provider) |
| `KILO_ORG_ID` | endpoint |  |  | kilo | Kilo organization ID for gateway requests |
| `KILO_AUTH_CONTENT` | token | yes | yes |  | Inline auth.json JSON (process-local credentials) |
| `KILO_CONFIG_CONTENT` | token | yes |  |  | Inline config JSON; may carry provider apiKey options |
| `KILO_CONFIG` | path |  |  |  | Path to extra config file |
| `KILO_CONFIG_DIR` | path |  |  |  | Additional config directory |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key (models.dev env) |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key (models.dev env) |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `GOOGLE_GENERATIVE_AI_API_KEY` | api_key | yes | yes | google | Google Gemini key |
| `XDG_DATA_HOME` | path |  |  |  | Relocates auth.json to $XDG_DATA_HOME/kilo/ |

Credential files: `~/.local/share/kilo/auth.json`

Notes: opencode fork; provider env names come from models.dev catalog (+dozens more, e.g. GROQ_API_KEY, DEEPSEEK_API_KEY, AWS_* for Bedrock). Kilo provider autoloads with 'anonymous' key (free models) when no credentials.

Refs: packages/opencode/src/kilocode/provider/provider.ts; packages/opencode/src/provider/models.ts; packages/opencode/src/auth/index.ts; packages/core/src/credential.ts; packages/core/src/global.ts; packages/core/src/flag/flag.ts; packages/opencode/src/acp/service.ts

<a id="kimchi"></a>
### Kimchi

`kimchi` · v1.28.1 · binary · evidence: **source** · [repo](https://github.com/getkimchi/kimchi)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `KIMCHI_API_KEY` | api_key | yes | yes |  | Kimchi/CAST AI gateway API key; overrides config.json |
| `KIMCHI_REGION` | endpoint |  |  |  | Gateway region (us, eu, self-hosted) |
| `KIMCHI_BASE_URL` | endpoint |  |  |  | Overrides LLM gateway base URL |
| `KIMCHI_CODING_AGENT_DIR` | path |  |  |  | Harness dir holding auth.json (default ~/.config/kimchi/harness) |

Credential files: `~/.config/kimchi/config.json`, `~/.config/kimchi/harness/auth.json`

Notes: pi fork with built-in providers disabled (KIMCHI_DISABLE_BUILTIN_PROVIDERS=1); all models via Kimchi gateway. SSO login uses localhost:8765 callback; headless allows pasting redirect URL. KIMCHI_OAUTH_* override SSO endpoints.

Refs: README.md (Authentication, CAST AI SSO login); src/config.ts; src/entry.ts; src/modes/acp/server.ts; src/cli.ts; src/regions.ts

<a id="kimi"></a>
### Kimi CLI

`kimi` · v1.52.0 · binary · evidence: **source** · [repo](https://github.com/MoonshotAI/kimi-cli)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `KIMI_API_KEY` | api_key | yes |  |  | Overrides model config key |
| `KIMI_BASE_URL` | endpoint |  |  |  | API base URL |
| `KIMI_MODEL_NAME` | selector |  |  |  | Model name |
| `KIMI_SHARE_DIR` | path |  |  |  | Relocates ~/.kimi |

Credential files: `~/.kimi/credentials/kimi-code.json`

Notes: ACP gate checks only the OAuth token file: API key alone still gets auth_required. Copy the token file or run `kimi login` (device code).

Refs: https://github.com/MoonshotAI/kimi-cli src/kimi_cli/acp/server.py

<a id="kiro"></a>
### Kiro CLI

`kiro` · v2.37.1 · binary · evidence: **docs** · [repo](https://github.com/kirodotdev/Kiro)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `KIRO_API_KEY` | api_key | yes | yes |  | ksk_ key (paid plans) |
| `KIRO_HOME` | path |  |  |  | Relocates global Kiro dir |

Credential files: `~/.local/share/kiro-cli/data.sqlite3`

Notes: Restart the agent after out-of-band login.

Refs: https://kiro.dev/docs/cli/acp/; https://kiro.dev/docs/getting-started/authentication/

<a id="minimax-code"></a>
### MiniMax Code

`minimax-code` · v0.2.7 · npx · evidence: **bundle** · [repo](https://agent.minimax.io)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `MINIMAX_API_KEY` | api_key | yes | yes | minimax | MiniMax (global) API key; env fallback in provider auth resolution |
| `MINIMAX_CN_API_KEY` | api_key | yes | yes | minimax-cn | MiniMax China API key |
| `ANTHROPIC_API_KEY` | api_key | yes |  | anthropic | Anthropic key, used if an Anthropic model is selected |
| `ANTHROPIC_OAUTH_TOKEN` | token | yes |  | anthropic | Anthropic OAuth token, checked before ANTHROPIC_API_KEY |
| `OPENAI_API_KEY` | api_key | yes |  | openai | OpenAI key for OpenAI models |
| `GEMINI_API_KEY` | api_key | yes |  | google | Google Gemini key |
| `OPENROUTER_API_KEY` | api_key | yes |  | openrouter | OpenRouter key |
| `DEEPSEEK_API_KEY` | api_key | yes |  | deepseek | DeepSeek key |
| `MOONSHOT_API_KEY` | api_key | yes |  | moonshotai | Moonshot/Kimi key |
| `COPILOT_GITHUB_TOKEN` | token | yes |  | github-copilot | GitHub Copilot token |
| `AWS_BEARER_TOKEN_BEDROCK` | token | yes |  | amazon-bedrock | Bedrock bearer token (or AWS_PROFILE / AWS_ACCESS_KEY_ID+SECRET) |
| `MCODE_PROVIDER_API_KEY` | api_key | yes |  |  | Read only by `mcode provider add/set-minimax-key` to persist a key |
| `MAVIS_REGION` | endpoint |  |  | minimax | MiniMax account region: 'en' (global) else 'cn' |
| `MINIMAX_DATA_DIR` | path |  |  |  | Relocates data/credential dir (alias MAVIS_DATA_DIR); default ~/.minimax |

Credential files: `~/.minimax/`

Notes: Closed-source pi-ai based bundle. Primary auth is `mcode login` (MiniMax browser OAuth). Env keys are pi-ai fallbacks; model/provider selection is via saved config, not env. +20 more provider keys (groq, xai, mistral, zai, together...).

Refs: npm @minimax-ai/code@0.2.7 chunks/chunk-BPRXRI4W.js (JQn env map, PB/hasAuth); chunks/provider-command-MKFDOYFC.js; package/README.md

<a id="minion-code"></a>
### Minion Code

`minion-code` · v0.1.44 · uvx · evidence: **source** · [repo](https://github.com/femto/minion-code)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `OPENROUTER_API_KEY` | api_key | yes |  | openrouter | Passes ACP auth gate; LLM itself configured via minion config.yaml |
| `OPENAI_API_KEY` | api_key | yes |  | openai | Passes ACP auth gate; used by minion LLM config |
| `ANTHROPIC_API_KEY` | api_key | yes |  | anthropic | Passes ACP auth gate; used by minion LLM config |
| `MINION_API_ENDPOINT` | endpoint |  |  | openrouter | OpenAI-compatible endpoint for OAuth creds; default openrouter.ai/api/v1 |
| `MINION_ROOT` | path |  |  |  | Minion root; config at MINION_ROOT/config/config.yaml |
| `MINION_OAUTH_CALLBACK_PORT` | endpoint |  |  | openrouter | Local OAuth callback port (default 3000) |

Credential files: `~/.minion/credentials.json`, `~/.minion/config.yaml`, `~/.minion/minion-code.json`

Notes: new_session only checks env keys exist; actual model routing uses minion framework config.yaml (~/.minion or MINION_ROOT), so a config entry referencing the key/model is also needed. OpenRouter OAuth (browser, localhost:3000) stores key in credentials.json.

Refs: minion_code/acp_server/agent.py:160-170,494-522; minion_code/acp_server/auth.py; README.md

<a id="mistral-vibe"></a>
### Mistral Vibe

`mistral-vibe` · v3.0.4 · binary · evidence: **source** · [repo](https://github.com/mistralai/mistral-vibe)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `MISTRAL_API_KEY` | api_key | yes | yes |  | Mistral API key |
| `VIBE_HOME` | path |  |  |  | Relocates ~/.vibe |
| `VIBE_CUSTOM_CONSOLE_URL` | endpoint |  |  |  | Pins custom admin console URL |

Credential files: `~/.vibe/.env`, `OS keyring`

Notes: Sign-out unavailable when key comes from env.

Refs: https://github.com/mistralai/mistral-vibe vibe/setup/auth/api_key_persistence.py

<a id="nova"></a>
### Nova

`nova` · v1.1.63 · npx · evidence: **bundle** · [repo](https://github.com/Compass-Agentic-Platform/nova)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key; env wins over stored credential |
| `COMPASS_API_KEY` | api_key | yes | yes | compass | Compass platform key; keyring-stored key takes precedence |
| `COMPASS_ANTHROPIC_BASE_URL` | endpoint |  |  | anthropic | Override Anthropic base URL |
| `GEMINI_API_KEY` | api_key | yes | yes | gemini | Gemini key |
| `DEEPSEEK_API_KEY` | api_key | yes | yes | deepseek | DeepSeek key |
| `MISTRAL_API_KEY` | api_key | yes | yes | mistral | Mistral key |
| `GROK_API_KEY` | api_key | yes | yes | grok | xAI Grok key |
| `ZAI_API_KEY` | api_key | yes | yes | zai | Z.AI key |
| `MINIMAX_API_KEY` | api_key | yes | yes | minimax | MiniMax key |
| `OLLAMA_API_KEY` | api_key | yes | yes | ollama | Ollama key |
| `HF_TOKEN` | api_key | yes | yes | huggingface | Hugging Face token |
| `COMPASS_MODEL` | selector |  |  |  | Override default model |
| `COMPASS_CONFIG` | path |  |  |  | Config file path override |
| `ACP_REQUIRE_AUTH` | selector |  |  |  | 'true' forces ACP authenticate even if credentials exist |

Credential files: `~/.nova/credentials.enc`, `system keyring (service for Nova/Compass)`, `~/.nova/consent.json`

Notes: Obfuscated closed-source bundle. OpenAI provider ignores OPENAI_API_KEY env (uses ChatGPT OAuth). `nova setup --non-interactive` stores ANTHROPIC_API_KEY. Consent prompt may be needed first; unverified headless.

Refs: npm @compass-ai/nova@1.1.63 dist/cli.js (Mg/TU env maps, getApiKey, getCompassApiKey, PLe, ensureAuthenticated); https://github.com/Compass-Agentic-Platform/nova

<a id="opencode"></a>
### OpenCode

`opencode` · v2.2.5 · binary · evidence: **source** · [repo](https://github.com/anomalyco/opencode)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `OPENCODE_API_KEY` | api_key | yes | yes | opencode | OpenCode Zen key |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key |
| `GEMINI_API_KEY` | api_key | yes | yes | google | Google Gemini key |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `OPENCODE_CONFIG_CONTENT` | selector |  |  |  | Inline config JSON (providers, models) |

Credential files: `~/.local/share/opencode/ (SQLite; legacy auth.json)`

Notes: Provider keys come from the models.dev catalog (+many more). Auth errors surface on prompt only.

Refs: https://github.com/anomalyco/opencode packages/core/src/integration.ts

<a id="opencode-v2"></a>
### OpenCode V2

`opencode-v2` · v2.2.5 · binary · evidence: **source** · [repo](https://github.com/anomalyco/opencode)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `OPENCODE_API_KEY` | api_key | yes | yes | opencode | OpenCode Zen key |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key |
| `GEMINI_API_KEY` | api_key | yes | yes | google | Google Gemini key |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `OPENCODE_CONFIG_CONTENT` | selector |  |  |  | Inline config JSON (providers, models) |

Credential files: `~/.local/share/opencode/ (SQLite; legacy auth.json)`

Notes: Provider keys come from the models.dev catalog (+many more). Auth errors surface on prompt only.

Refs: https://github.com/anomalyco/opencode packages/core/src/integration.ts

<a id="pi-acp"></a>
### pi ACP

`pi-acp` · v0.0.34 · npx · evidence: **source** · [repo](https://github.com/svkozak/pi-acp)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key |
| `GEMINI_API_KEY` | api_key | yes | yes | google | Google Gemini key |
| `XAI_API_KEY` | api_key | yes | yes | xai | xAI key |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key |
| `MISTRAL_API_KEY` | api_key | yes | yes | mistral | Mistral key |
| `DEEPSEEK_API_KEY` | api_key | yes | yes | deepseek | DeepSeek key |
| `GROQ_API_KEY` | api_key | yes | yes | groq | Groq key |
| `AZURE_OPENAI_API_KEY` | api_key | yes | yes | azure-openai | Azure OpenAI key |
| `ZAI_API_KEY` | api_key | yes | yes | zai | Z.ai key |
| `PI_CODING_AGENT_DIR` | path |  |  |  | Relocates ~/.pi/agent |
| `PI_ACP_PI_COMMAND` | path |  |  |  | Path/command of the pi binary |

Credential files: `~/.pi/agent/auth.json`

Notes: Requires separately installed `pi`. ~35 provider keys total (+25 more). Only models of providers with creds are offered.

Refs: https://github.com/badlogic/pi-mono packages/ai/src; https://github.com/svkozak/pi-acp src/acp/agent.ts

<a id="poolside"></a>
### Poolside

`poolside` · v1.0.16 · binary · evidence: **docs** · [repo](https://github.com/poolsideai/pool)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `POOLSIDE_API_KEY` | api_key | yes | yes |  | API key for Poolside or OpenAI-compatible provider, with base URL |
| `POOLSIDE_STANDALONE_BASE_URL` | endpoint |  |  |  | Provider base URL; https://inference.poolside.ai for Poolside Platform |
| `POOLSIDE_STANDALONE_MODEL` | selector |  |  |  | Model ID to use instead of default |

Credential files: `~/.config/poolside/credentials.json`

Notes: Closed-source Go binary; README documents env for headless/CI (pool exec), ACP use assumed same. Interactive `pool login` (Poolside or OpenRouter account). docs.poolside.ai access-restricted.

Refs: https://github.com/poolsideai/pool README.md (Run non-interactively, OpenAI-compatible API, Configuration)

<a id="qoder"></a>
### Qoder CLI

`qoder` · v0.2.14 · npx · evidence: **bundle** · [repo](https://qoder.com)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `QODER_PERSONAL_ACCESS_TOKEN` | token | yes | yes |  | Personal access token; auto-login via PAT |
| `QODER_PAT` | token | yes | yes |  | Alias for QODER_PERSONAL_ACCESS_TOKEN, checked first |
| `QODER_CONFIG_DIR` | path |  |  |  | Config/credential dir (default ~/.qoder) |
| `NO_BROWSER` | selector |  |  |  | Print login URL instead of opening browser |

Credential files: `~/.qoder/`

Notes: Closed-source (Gemini CLI fork). PAT created at qoder.com/account/integrations. Models are Qoder-hosted; no BYO provider keys via env found.

Refs: npm @qoder-ai/qodercli@0.2.14 README.md (认证相关环境变量); bundle/qodercli.js (qoder-pat loginWithPAT)

<a id="qwen-code"></a>
### Qwen Code

`qwen-code` · v0.26.7 · npx · evidence: **source** · [repo](https://github.com/QwenLM/qwen-code)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI-compatible key |
| `OPENAI_BASE_URL` | endpoint |  |  | openai | OpenAI-compatible base URL |
| `OPENAI_MODEL` | selector |  |  | openai | Model id |
| `ANTHROPIC_API_KEY` | api_key | yes |  | anthropic | Anthropic key |
| `ANTHROPIC_BASE_URL` | endpoint |  |  | anthropic | Anthropic base URL |
| `GEMINI_API_KEY` | api_key | yes |  | gemini | Gemini key |

Credential files: `~/.qwen/settings.json`, `~/.qwen/.env`, `~/.qwen/oauth_creds.json`

Notes: Non-OpenAI providers need security.auth.selectedType in settings.json or authenticate(<type>). Qwen OAuth free tier discontinued 2026-04.

Refs: https://github.com/QwenLM/qwen-code packages/core/src/models/constants.ts

<a id="sigit"></a>
### siGit Code

`sigit` · v1.7.8 · binary, npx · evidence: **source** · [repo](https://github.com/getsigit/sigit)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `OPENAI_API_KEY` | api_key | yes | yes | openai-compatible | Remote provider key; needs OPENAI_BASE_URL too; applied in ACP |
| `OPENAI_BASE_URL` | endpoint |  |  | openai-compatible | OpenAI-compatible endpoint; override ignored unless both set |
| `SIGIT_MODEL` | selector |  |  |  | Model for the OPENAI_BASE_URL override |
| `SIGIT_CONFIG_DIR` | path |  |  |  | Config dir for credentials.toml/providers.toml; default ~/.config/sigit |
| `SIGIT_API_URL` | endpoint |  |  | sigit | Account API host; default https://sigit.si |
| `SIGIT_CLOUD_URL` | endpoint |  |  | sigit | Cloud inference endpoint; default https://sigit.si/api/v1 |

Credential files: `~/.config/sigit/credentials.toml`, `~/.config/sigit/providers.toml`

Notes: No session-token env var; siGit Cloud requires `sigit login` (email/password). Without login or override it falls back to on-device local inference (no auth needed).

Refs: crates/cli/src/provider.rs; crates/sigit-agent/src/credentials.rs; crates/cli/src/account.rs; docs/headless.md

<a id="stakpak"></a>
### Stakpak

`stakpak` · v0.3.88 · binary · evidence: **source** · [repo](https://github.com/stakpak/agent)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `STAKPAK_API_KEY` | api_key | yes | yes | stakpak | Stakpak platform key; overrides profile key, passes ACP session check |
| `STAKPAK_API_ENDPOINT` | endpoint |  |  | stakpak | Stakpak API endpoint; default https://apiv2.stakpak.dev |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | BYOK Anthropic key, env fallback in provider auth |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | BYOK OpenAI key |
| `GEMINI_API_KEY` | api_key | yes | yes | gemini | BYOK Gemini key |
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | BYOK OpenRouter key |
| `STAKPAK_PROFILE` | selector |  |  |  | Selects config profile in ~/.stakpak/config.toml |

Credential files: `~/.stakpak/config.toml`, `~/.stakpak/auth.toml (legacy, migrated)`

Notes: BYOK keys may need profile provider='local' (default 'remote' uses Stakpak API). Bedrock configured in config.toml via AWS credential chain (AWS_PROFILE/AWS_REGION). ACP 'stakpak' browser auth saves key to config.

Refs: cli/src/commands/acp/server.rs:1665-1720; cli/src/config/app.rs:148-160,448-466,804-816; libs/ai/src/registry/mod.rs

<a id="vtcode"></a>
### VT Code

`vtcode` · v0.96.14 · binary · evidence: **source** · [repo](https://github.com/vinhnx/VTCode)

| Variable | Kind | Secret | Sufficient | Provider | Description |
|---|---|---|---|---|---|
| `OPENROUTER_API_KEY` | api_key | yes | yes | openrouter | OpenRouter key; default provider is openrouter |
| `OPENAI_API_KEY` | api_key | yes | yes | openai | OpenAI key |
| `ANTHROPIC_API_KEY` | api_key | yes | yes | anthropic | Anthropic key |
| `GEMINI_API_KEY` | api_key | yes | yes | gemini | Gemini key (GOOGLE_API_KEY alt) |
| `DEEPSEEK_API_KEY` | api_key | yes | yes | deepseek | DeepSeek key |
| `XAI_API_KEY` | api_key | yes | yes | xai | xAI key |
| `MISTRAL_API_KEY` | api_key | yes | yes | mistral | Mistral key |
| `ZAI_API_KEY` | api_key | yes | yes | zai | Z.AI key |
| `MOONSHOT_API_KEY` | api_key | yes | yes | moonshot | Moonshot key |
| `MINIMAX_API_KEY` | api_key | yes | yes | minimax | MiniMax key |
| `HF_TOKEN` | api_key | yes | yes | huggingface | Hugging Face token |
| `OPENAI_BASE_URL` | endpoint |  |  | openai | Per-provider base URL (also ANTHROPIC_/OPENROUTER_/OLLAMA_BASE_URL etc.) |
| `VTCODE_PROVIDER` | selector |  |  |  | Override provider (default openrouter) |
| `VTCODE_HOME` | path |  |  |  | Legacy home dir override (default ~/.vtcode) |
| `VTCODE_CONFIG` | path |  |  |  | Config dir override (default ~/.config/vtcode) |
| `VTCODE_DISABLE_KEYRING` | selector |  |  |  | Controls OS keyring use for credential storage |

Credential files: `~/.config/vtcode/auth/auth.json`, `~/.vtcode/auth.json`, `OS keyring`

Notes: ACP advertises env-var auth methods (env-api-keys, env-base-urls) plus OpenAI/OpenRouter OAuth and `vtcode login`. Set VTCODE_PROVIDER to match the key's provider. +15 more keys (OLLAMA, LMSTUDIO, QWEN, NVIDIA, POOLSIDE, AI_GATEWAY...).

Refs: crates/codegen/vtcode-acp/src/zed/agent/handlers.rs:226-300; crates/common/vtcode-commons/src/provider.rs:128-154; crates/codegen/vtcode-core/src/core/agent/config.rs:168; crates/codegen/vtcode-auth/src/storage_paths.rs
