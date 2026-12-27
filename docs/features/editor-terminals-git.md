# Editor, terminals and git

The everyday tools, built to stay out of the way: you mostly read code here and make small fixes, and that should be just as easy on a phone.

<!-- TODO: desktop and phone screenshots: Code section, a terminal -->

## Editor

The **Code** section has a file explorer and a Monaco editor (the editor from VS Code).

- Syntax highlighting for about 35 languages.
- Files open **read-only**. Choose **Enable edit mode** to change them, and save with **Ctrl/Cmd+S** or **Save**.
- **Markdown** and **PlantUML** files have a **Source / Preview** toggle.
- In files with merge conflicts, resolve each conflict with **Accept mine / theirs / both**.
- Find in the current file through **More actions → Find**.

**Explorer:** **Back**, **Forward**, **Go up** and **Collapse tree**. Open a file's context menu to **Add to context** for the agent, **Download**, **Rename**, **Delete**, or create files and folders.

**Keyboard shortcuts:** Ctrl/Cmd+W closes a tab, Ctrl+Q / Ctrl+E switch tabs, Ctrl+2 closes the other tabs. The number of open tabs is limited (10 on desktop, 2 on a phone by default; change it in **Settings → Tabs**).

Drag a file tab to move it; on a phone, press and hold the tab, then drag (release without moving for its menu).

## Terminals

Terminals live in **Deploy → Terminal**.

- **New Terminal** opens a shell on the agent machine, or inside a service's container if you pick one.
- Open several as tabs. They keep running when you close the page or lose the connection; when you come back, the most recent output is shown again.
- The **@** button adds the terminal to the agent's context, so it can see what you ran.
- An agent can read a terminal's output and type into it through `mrgr terminal`, for example to check the dev server it asked you to start. See [What agents can do in mrgr](agent-access.md).
- On a touchscreen, a toolbar adds **^C**, **^D**, **^Z**, **Tab**, **↑** and **↓**.

## Git

The branch selector in the **Code** and **Review** headers:

- Search and switch branches, with ↑/↓ counts against the remote. If local changes would be overwritten, choose **Stash & Switch**.
- **Create New Branch**.
- **Actions:** **Refresh**, **Push**, **Pull** and **Reset** (discards all uncommitted changes, after a confirmation).

Staging, committing and merging happen in [Review](projects-and-review.md).

## Limitations and roadmap

- **No code intelligence yet:** completion, hover, go-to-definition and diagnostics from language servers are planned.
- **Project-wide search** is not available yet (the search pane is a placeholder).
- Terminals stop when the agent container restarts, and only the latest part of their output is shown after reconnecting.
- No commit history view yet.
