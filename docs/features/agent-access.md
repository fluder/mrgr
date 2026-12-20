# What agents can do in mrgr

Most of what you can do in mrgr, an agent can do too: open the app in the live browser, read a terminal, deploy to a dev environment, read the logs, hand in its work. That's what lets an agent check its own change before you look at it, instead of telling you it "should work".

<!-- TODO: phone screenshot: the live browser an agent is driving, next to its chat -->

## How it fits your day

You ask the agent: *"Add a 'company name' field to signup and store it."* Then you leave.

The agent adds the field, the API parameter and a migration in its own workspace. It deploys its workspace to your dev environment, runs the migration through a terminal, opens the signup page in the live browser and submits the form. The network log shows a `500`; the backend logs say the new column is missing from the insert. It fixes the query, redeploys, submits again and gets a `201`. Then it hands its work in. In the chat you see each step it took, and in Review the change itself.

You can watch any of this live, from any device: the browser it's driving, the deploy it started, the terminal it's typing into.

## The `mrgr` command

Every agent session gets a `mrgr` command in its shell. The agent uses it like any other tool:

| Area | What the agent can do |
|---|---|
| `mrgr browser` | List browser sessions, open a URL, click, type, scroll, press keys, read the page or parts of it, take screenshots, read the network log, upload and download files |
| `mrgr terminal` | List terminals, read their output, send input |
| `mrgr deployment` | List environments and services, deploy (including its own workspace with `--worktree`), stop, restart, check status, read logs |
| `mrgr worktree` | Hand in its work as named changes, sync with what landed in the branch, list conflicted changes |
| `mrgr msg`, `task`, `kb`, `notes`, `reminder`, `team`, `usage` | In a [team](teams.md): talk to other members and to you, pass tasks along, keep its knowledge and notes |

Everything the agent does through `mrgr` shows up in the UI as it happens.

## What's allowed

- **Inside its workspace** the agent edits files, runs builds and tests, and uses its normal tools without asking: nothing it does there reaches your branch until it hands the work in and you review it. See [Projects and review](projects-and-review.md).
- **The `mrgr` command enforces its own rules** instead of asking you each time. For example, an agent can deploy its own workspace to a test environment, but never to production.
- **Read-only mode** (the toggle in the Agent pane) refuses the agent's edit, delete and move actions, for sessions where you only want answers.
- **Agents run in a sandbox** (a jail per session) with limited access to the rest of the machine. See the [security notes](../../README.md#security).

## On a phone

Watching an agent work is a good fit for a phone: open its chat, or the live browser it's driving, and step in when you see it go wrong.

## Limitations and roadmap

- No per-session permissions yet: you can't approve or deny individual actions from the UI, and there are no permission defaults per session. Planned: approve/deny for actions that reach outside the workspace.
- No hand-in reports yet: the evidence of what the agent checked is in its chat, not attached to the change. Planned: a report with checks, screenshots and log excerpts shown in Review next to the changes.
