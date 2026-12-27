# Teams

A team is a small, fixed group of agents you put together once and use on your projects, each with a job: someone who coordinates, someone who writes the code, someone who runs the environments. Each member has its own chat with you, they pass work to each other as tasks, and their finished work arrives in your [Review](projects-and-review.md) like any other agent's.

The team doesn't grow by itself. Agents never create other agents; every member is one you added, with the agent, model and instructions you chose.

<!-- TODO: phone screenshot: team sidebar with members, one member chat open -->

## How it fits your day

In the morning you write to the member you use as a lead: *"Customers can't export invoices as PDF."* It opens a task and assigns it to the developer. The developer fixes the export in its own task folder and hands the task back; the lead asks the ops member to deploy it to test and check it. At lunch you open the task board on your phone: the task is **In review**. You read the diff, take it, and it lands in your branch.

Meanwhile, the ops member has written to you: the test deploy is slow. You reply in its chat. The other members keep working; your message is the only one that interrupts.

## Setting up a team

Teams are defined once and reused across projects.

1. **Settings → Teams → Add team**, then **Add member** for each member:

   | Field | What it's for |
   |---|---|
   | **Name** | How you and the other members address it |
   | **Role** | Its job in one line, e.g. "Developer: writes and verifies code" |
   | **Persona** | How it works, in your words |
   | **Agent**, **Model**, **Effort** | Any installed [ACP agent](agents.md) and its model. Members can use different agents, e.g. a different model for the member that checks the work |

   **Copy team** and **Copy to…** duplicate teams and members; a copied member starts with empty knowledge. **Templates** lets you change the prompts mrgr gives members, for all teams, one team or one member.
2. In a managed project, open the agent pane and choose **Set up team** (or the ⚙ **Team for this project**). Pick the team, turn individual members on or off for this project, and set the limits described below.

A project has one team (or none), and one team can be used in several projects. Teams work in managed projects (cloned, or a folder opened as managed), not in plain folder projects.

There is no built-in lead role: a "lead" is just a member whose persona says it coordinates.

## Talking to members

- **One chat per member.** The team sidebar lists the members with their state; open one to see its **Chat**, its **Talker** and **Doer** (every tool call of each) and, from the ⋯ menu, its **Knowledge**.
- **Your messages come first.** A message from you interrupts the member's current turn; messages between members wait until the member's turn ends.
- Members write to you with `mrgr msg send user "…"`. You see an unread mark in the sidebar and get a push notification.
- **Questions to you:** when a member needs your decision, it asks a question that stays open until it is settled, with a line of advice and a few short answers if it has them. Open questions are listed above the chat, those that stop its work first. Click an answer or reply in your own words: the member gets your answer together with the question. A member can change a question, withdraw it or open it again.
- **Rotate** asks a member to write down where it is and start a fresh session, when its context gets long.

## How members work together

Members use the `mrgr` command inside their sessions:

- **Messages:** `mrgr msg send <member|user> "…"` (with `--urgent` to interrupt, `--file` for attachments). A busy member gets them after its turn; an idle member is woken up.
- **Questions to you:** `mrgr msg ask user "…"` (with `--advice`, `--answer`, `--stops-work`); `mrgr msg questions` lists the open ones.
- **Tasks:** every piece of work is a task with an owner and a holder. `mrgr task start` gives the member its own folder for that task, `mrgr worktree merge` records a change, and `mrgr task transfer`, `assign`, `done` and `deliver` pass the work along. **Deliver** puts the task's changes into your Review.
- **Reading a change:** `mrgr task diff <task>` shows a member the files and the diff of a task's handed-in changes, also of a task it does not hold. `--stat` gives only the list of files, `--change` one change, and paths narrow it down. It prints at most 400 lines and 60,000 characters and names what it left out; `--lines` raises both. It changes nothing.
- **Memory that survives restarts:** a state note (`mrgr notes`), a knowledge base per member and project (`mrgr kb`: rules, preferences, facts, experience), short reminders tied to events (a task returned, a review, a message from you), and timed reminders (`mrgr reminder in 2h …`, `every mon-fri 10:00 …`).
- `mrgr team list` shows the teammates and what they're doing; `mrgr usage` shows the token use.

## The task board

The **Team** item in the activity bar opens the task board: **In review**, **Now**, **Open** and **Closed**. Open a task to see its changes, its history and its discussion. You can create tasks (**New task**), assign them, comment (the comment goes to whoever holds the task), watch them, close or drop them, and find and **Restore** dropped work.

When you review a delivered task, what you take lands in your branch; what you send back returns to the member with your reason.

## Limits you set

In **Team for this project**:

- **Rounds limit:** how many messages members may exchange without you before further messages are held until you write.
- **Daily token budget:** for the whole team (two limits: cached tokens, read from the prompt cache, and non-cached tokens; either one reached pauses new work), for your requests and for each Telegram person (on the total). At 80 % you get a warning; at 100 % new work from that requester pauses (your own messages are never paused). **Token usage** (Σ in the sidebar) shows use by member, task and requester.
- **Session upkeep:** how often members are reminded of their notes, when sessions rotate (by size or after idle time), and how much of the conversation a fresh session gets.
- **Branch:** the branch the team works on.

## Telegram

Each member can have its own Telegram bot (**Team for this project → Telegram**: bot token and allowed Telegram ids). Allowed people write to the bot as if they wrote in the member's chat, and the member can reply to them. A member's question to them arrives as plain text with its advice and answers; they answer with a normal message. Bots keep running when the project isn't open in the browser.

## On a phone

The sidebar, member chats and task board work on a phone; push notifications tell you when a member writes to you, and Telegram is an alternative channel for quick questions.

## Limitations and roadmap

- No shared team thread or @mentions: you talk to members one by one, and coordination between them happens through messages and tasks.
- No per-member permissions or per-member token budgets.
- One branch per team for now.
- Push notifications only for messages to you and budget alerts, not for task events.
