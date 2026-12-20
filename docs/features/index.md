# Features

mrgr is built for moving between projects and staying on top of each one: see what the agent did, read the diff, try the running app, deploy. Every part of that works the same on a laptop and on a phone.

## [On your phone](mobile.md)

<!-- TODO: phone screenshot: Agent pane full screen -->

Install mrgr from the browser and it opens as a full-screen app. Swipe between Code, Review and Deploy, open the agent full screen, type into the editor and terminals with a keyboard built for them, and get a push notification when an agent finishes or hands in work.

## [Projects and review](projects-and-review.md)

<!-- TODO: phone screenshot: Agent changes in Review -->

Clone a repository and run several agent sessions on it, each in its own workspace. Agents never write into your branch: they hand in their work as a list of named changes. You land what you approve, send the rest back to the agent with a reason, or drop it. Changes that don't apply are marked, not blocking, and your last action can be undone.

## [Coding agents](agents.md)

<!-- TODO: screenshot: agent chat with an Edit tool widget showing a diff -->

Install Claude, Codex, Gemini CLI, OpenCode or any other agent from the Agent Client Protocol registry, log in from the UI, and pick a model per session. The chat shows what the agent read, ran and edited, with diffs inline.

## [Teams](teams.md)

<!-- TODO: phone screenshot: team sidebar and a member chat -->

Put together a small, fixed team once and use it on your projects, each member with its own job, agent and model. Talk to each member in its own chat, follow their work on a task board, and set limits on rounds and tokens. Agents never add other agents.

## [What agents can do in mrgr](agent-access.md)

<!-- TODO: phone screenshot: live browser driven by an agent -->

Agents use mrgr the way you do: they drive the live browser, read terminals, deploy and read logs through the `mrgr` command, so they can check their own change before handing it in. Inside their workspace they work freely; the `mrgr` command enforces its own rules, such as never deploying a workspace to production.

## [Live browser](live-browser.md)

<!-- TODO: phone screenshot: streamed browser showing a web app -->

A real Chromium runs next to your code and streams to your screen. Tap, scroll and type into the app you're building, check the console and network requests, and switch to a phone-sized viewport to see what your users will see.

## [Deployments](deployments.md)

<!-- TODO: screenshot: Deploy → Services with status badges -->

Describe your environments once (Docker Compose or DTool, plus a vault for secrets), then deploy a service, follow its logs or open a shell inside it from the same UI.

## [Editor, terminals and git](editor-terminals-git.md)

<!-- TODO: screenshot: Code section with explorer and editor -->

A Monaco editor with a file explorer, terminals that keep running when you close the tab, and git with branches, stashes, push and pull.

## [Tech debt you can see](tech-debt.md)

<!-- TODO: phone screenshot: Tech debt list -->

All `TODO` and `FIXME` comments of the project in one list: add one from the editor, edit or remove it from the list, and hand the ones you pick to an agent.
