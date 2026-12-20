# Projects and review

The agent writes fast; the slow, important part is deciding what to keep. In mrgr, agents never write into your branch. Each session works in its own workspace and hands its work in as a short list of named changes. Reviewing means going down that list and deciding, change by change, what lands, what goes back to the agent with your reason, and what is dropped. That works with your thumb as well as with a mouse.

<!-- TODO: phone screenshot: Agent changes in Review, one change rejected with a reason -->

## How it fits your day

In the morning you start two agent sessions: one fixes the signup bug, the other adds an export endpoint. At lunch, on your phone, you open Review. The signup session handed in three changes: "add form validation", "show error under the field", "refactor the user model". You reject the refactor with a reason, "only if it doesn't touch the API", and submit. The first two land in your branch; the refactor goes back to the agent, which reworks it and hands it in again. The export session's change doesn't apply on top of the signup work; you choose **Ask agent to fix** and carry on.

## Projects

The **Dashboard** has **Recent projects**, **New** and **Browse**.

- **From a repository (managed):** under **New**, choose **Clone repository** and paste the URL (HTTPS or SSH). mrgr clones it and manages it with [jj (Jujutsu)](https://jj-vcs.github.io/jj/) on top of git. Your remote stays an ordinary git repository.
- **From a folder:** under **Browse**, pick a folder inside the agent's root folder and choose **Open as managed** (same model as a clone) or **Open as new project** (plain git, see the end of this page).
- **Private repositories:** add an SSH key in **Settings → Keys** and pick it in the clone form's **SSH key** field.
- Switch projects from the dashboard or the account menu. Each project keeps its own sessions and history. **Remove** only takes a project off the dashboard; its files stay.

## How agent work reaches your branch

```
session A ──┐                      ┌── add form validation        ──▶ lands in your branch
session B ──┼── hand in ──▶ Review ├── show error under the field ──▶ lands in your branch
session C ──┘                      └── refactor the user model    ──▶ back to the agent, with your reason
```

- **Your branch is yours.** Agents never write into it and never push. Only what you land, and the commits you make, reach your branch and the remote.
- **Every session gets its own workspace.** The agent edits, builds and tests there freely. Nothing it does touches you or the other sessions until it hands its work in (`mrgr worktree merge "<what this change does>"`).
- **Work arrives as changes, not as a pile of files.** Each change has the agent's description and its own diff. Follow-up hand-ins for the same request are folded into the change that is already waiting.
- **Sessions stay current on their terms.** A session picks up what landed in the branch when it syncs (`mrgr worktree sync`), never in the middle of a task.

## Review: change by change

In **Review**, switch to **Agent changes**. Handed-in work is grouped by session; view it **By change** or as **All files of the delivery**, and open any file to see its diff.

- **Everything you've seen is approved by default.** You only act on what you don't want.
- **Reject** a single file (**Reject this file**), a whole change (**Reject the whole change**) or everything (**Reject all**), with a **Reason for the agent**. Rejected work goes back to the agent, which reworks it and hands it in again. If the session has already closed, you can start a **New session** that gets the rejected changes and your reasons, or **Discard them**.
- **Drop** a change (**Drop the change**, **Drop all**) when it shouldn't land and shouldn't be redone. It's removed right away and the agent is told not to redo it.
- **Submit** applies your decisions: approved changes land, rejected ones go back. Your decisions are kept until you submit, so you can start on the phone and finish on the laptop.
- **Land approved as** decides how approved work arrives: **Uncommitted** (edits in your working copy that you commit yourself) or **Commits** (one commit per change, with the agent's message and you as the author).
- The **Actions** menu has **Refresh**, **Push**, **Pull** and **Reset**; ahead/behind counts show how far you are from the remote. The branch menu has **Switch Branch** and **Create New Branch**.

With a [team](teams.md), delivered tasks arrive here the same way; what you reject goes back to the member that holds the task.

## Conflicts

A change that doesn't apply is marked in the list with the reason (it conflicts with your current edits, with the branch, or contains conflict markers itself). Everything else keeps working.

- **Ask agent to fix** sends it back to the agent to rebase and resolve.
- Conflicts in your own files show **Accept mine**, **Accept theirs** and **Accept both** above each conflict in the editor.
- Changes of a session that is still working can't be submitted until it finishes (or you stop it).

## Undo and recovery

- **Undo your last action.** After a stage, revert, commit, pull or review submit, the toast offers **Undo**. It is refused if the branch or an agent session changed in the meantime; edits you typed since then are kept.
- **Crash recovery.** Repository operations run with a restore point: if mrgr or the machine stops in the middle of one, the project is restored to its last clean state on the next start.

## Simple mode: folder projects

Folders opened with **Open as new project** use plain git: agents work directly in the folder, and Review shows ordinary file changes with **Stage**, **Unstage**, **Revert** and **Commit**. Pulls that need a merge show **Merge required**; a merge in progress can be finished with a commit or aborted. Open the folder as managed (or clone the repository) to get workspaces and change-by-change review.

## On a phone

Review, diffs, reject-with-reason and submit all work on a phone. Long diffs are easier on a bigger screen; your decisions are kept until you submit, so you can switch devices in the middle.

## Limitations and roadmap

- No branch picker when cloning: clone, then switch branches in the branch menu.
- No line-level selection inside a change: reject the file with a reason, or edit it yourself after it lands.
- Undo covers only your last action; undoing a whole agent run is not available.
- No commit history view for the remote branch yet.
