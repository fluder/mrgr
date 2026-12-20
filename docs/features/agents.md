# Coding agents

mrgr doesn't ship its own agent. It runs the ones you already use, through the [Agent Client Protocol](https://agentclientprotocol.com) (ACP), and shows you what they do.

<!-- TODO: desktop and phone screenshots: Settings → Agents, and a chat with tool widgets -->

## How it fits your day

You open the Agent pane, describe a change and let it work in its own workspace. The chat shows each file it read, each command it ran and each edit as a diff, plus what it did in the live browser. When it hands the work in, you go to Review to look at the whole change. Next time, you pick a cheaper model for a small fix, or switch to read-only mode to ask questions about the code without anything being edited.

## Install an agent

Go to **Settings → Agents → Install agent**, pick one from the list and choose **Install**.

- The list comes from the public ACP registry (Claude, Codex, Gemini CLI, OpenCode, goose and many more). Only agents that can run on your machine are shown.
- Each agent shows its state: **Checking…**, **Ready · N models**, **Not authenticated** or **Error**, with **Retry**, **Reset** (forget the login and local data) and **Remove**.
- Each agent gets its own home folder, so logins and settings of different agents don't mix. Your git config and SSH keys are shared with all of them.

## Log in

Choose **Authenticate** for the agent's default login, or **Other login methods** for the rest:

- **API keys and environment variables:** enter `NAME=value` pairs. They are stored in the agent's vault and masked in the UI. [ACP agents: authentication env vars](../acp-env-vars.md) lists which variables each agent reads.
- **Terminal login:** the agent's own login runs in a terminal inside mrgr.
- **Browser login:** if the login opens a web page, it appears in a [live browser](live-browser.md) running next to the agent, so redirects back to `localhost` just work, even on a phone.

If a prompt fails because the login expired, the chat shows an **Authenticate** button.

## Sessions

- Open several sessions per project as tabs (**New session**, **Close session**). In cloned projects, each session works in its [own workspace](projects-and-review.md#how-agent-work-reaches-your-branch), so sessions can run in parallel without touching each other or your branch.
- Review sends work back to its session: rejected changes go back with your reason, and **Ask agent to fix** handles a change that doesn't apply. Rejected changes of a closed session can start a **New session**.
- Per session, choose the agent (**Backend**), the **Model** (searchable, grouped by provider, or type a custom one) and the **Effort** level, when the agent supports them. New sessions start with your last choices.
- **Read-only mode** (the toggle in the Agent pane) asks the agent not to edit code and rejects its edit, delete and move actions. Use it to ask questions about the code.
- Add files, terminals or browser sessions to the agent's context with **Add to context** or the **@** button.
- Chat history, settings and your unsent draft are saved per project and restored when you come back.

## What the chat shows

Your prompts, the agent's replies as markdown, and a widget for each tool call: files read, commands run with their output, searches, and edits as diffs. **Stop** interrupts the agent at any time.

## Teams

Instead of separate sessions, you can give a project a fixed [team](teams.md): a few members with their own jobs, agents and models, each with its own chat, passing work to each other as tasks.

## Agents use mrgr too

Agents can drive the live browser, read terminals, deploy and hand in their work through the `mrgr` command, within the rules it enforces. See [What agents can do in mrgr](agent-access.md).

## Limitations and roadmap

- An agent's tool calls are approved automatically (in read-only mode, edits are rejected, but shell commands still run). Approve/deny per action is planned; see [What agents can do in mrgr](agent-access.md#limitations-and-roadmap).
- After an agent restarts, it doesn't remember the earlier conversation; only the chat history in the UI is kept.
- The agent's plans and thinking are not shown yet.
