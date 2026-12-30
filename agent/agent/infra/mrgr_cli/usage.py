"""mrgr — drive the terminals, browsers, deployments and worktree of the current
mrgr agent session's project.

Usage:
  mrgr terminal list
  mrgr terminal content <terminal_id> [--limit=<n>] [--offset=<n>]
  mrgr terminal run <terminal_id> [--timeout=<s>] [--] <command>...
  mrgr terminal send <terminal_id> [--] <keys>...
  mrgr terminal close <terminal_id>
  mrgr browser list
  mrgr browser open [<url>]
  mrgr browser close <browser_id>
  mrgr browser content <browser_id> [--selector=<css>]...
  mrgr browser screenshot <browser_id>
  mrgr browser navigate <browser_id> <url>
  mrgr browser status <browser_id>
  mrgr browser fps <browser_id> [<fps>]
  mrgr browser attach <browser_id>
  mrgr browser detach <browser_id>
  mrgr browser click <browser_id> [<selector>] [--x=<n>] [--y=<n>] [--button=<btn>] [--double] [--modifiers=<n>]
  mrgr browser move <browser_id> [<selector>] [--x=<n>] [--y=<n>]
  mrgr browser scroll <browser_id> [<selector>] [--x=<n>] [--y=<n>] [--dx=<n>] [--dy=<n>] [--to] [--steps=<n>] [--duration=<ms>]
  mrgr browser wheel <browser_id> [<selector>] [--x=<n>] [--y=<n>] [--up=<n>] [--down=<n>] [--left=<n>] [--right=<n>] [--duration=<ms>]
  mrgr browser touchpad <browser_id> [<selector>] [--x=<n>] [--y=<n>] [--dx=<n>] [--dy=<n>] [--duration=<ms>]
  mrgr browser type <browser_id> [--] <text>...
  mrgr browser key <browser_id> <key> [--modifiers=<n>]
  mrgr browser network <browser_id> [--limit=<n>] [--filter=<text>] [--sse] [--clear]
  mrgr browser console <browser_id> [--limit=<n>] [--filter=<text>] [--clear]
  mrgr browser eval <browser_id> [--file=<path>] [--] [<js>...]
  mrgr browser downloads <browser_id>
  mrgr browser download <browser_id> <url>
  mrgr browser upload <browser_id> <selector> <names>...
  mrgr browser drop <browser_id> <selector> <names>...
  mrgr browser cdp <browser_id>
  mrgr android start [--wait=<s>]
  mrgr android status
  mrgr android stop
  mrgr android screenshot
  mrgr android tap <x> <y>
  mrgr android swipe <x> <y> <x2> <y2> [--ms=<n>]
  mrgr android type [--] <text>...
  mrgr android key <key>
  mrgr android install <apk>
  mrgr android shell [--] <command>...
  mrgr deployment envs
  mrgr deployment add <name> --vault=<vault> --env=<instance> [--engine=<engine>]
  mrgr deployment remove <name>
  mrgr deployment <env> list
  mrgr deployment <env> deploy [<services>...] [--branch | --worktree] [--verbose]
  mrgr deployment <env> bootstrap [--verbose]
  mrgr deployment <env> stop <services>...
  mrgr deployment <env> restart <services>...
  mrgr deployment <env> status [<services>...]
  mrgr deployment <env> logs [<services>...] [--lines=<n>] [--follow] [--for=<s>]
  mrgr deployment <env> ssh [--server=<name>]
  mrgr vault list
  mrgr vault files <vault>
  mrgr vault read <vault> <file>
  mrgr vault write <vault> <file> [--from=<path>]
  mrgr vault set <vault> <key> [--from=<path>]
  mrgr vault delete <vault> <file>
  mrgr vault key <vault>
  mrgr worktree conflicts
  mrgr worktree list
  mrgr worktree commit <message> [--summary=<text>]
  mrgr worktree merge <message> [--summary=<text>]
  mrgr worktree status
  mrgr worktree sync
  mrgr workspace diff [--stat] [--lines=<n>] [--] [<paths>...]
  mrgr team list
  mrgr team settings
  mrgr usage
  mrgr now
  mrgr msg send [--urgent] [--file=<path>]... <to> [--] [<text>...]
  mrgr msg confirm <id>
  mrgr msg ack <id>
  mrgr msg react <id> <emoji>
  mrgr msg ask [--advice=<text>] [--answer=<text>]... [--stops-work] <to> [--] [<text>...]
  mrgr msg questions
  mrgr msg change <id> [--advice=<text>] [--answer=<text>]... [--stops-work] [--] [<text>...]
  mrgr msg withdraw <id>
  mrgr msg reopen <id>
  mrgr notes write [--] <text>...
  mrgr notes set <section> [--] [<text>...]
  mrgr notes append <section> [--] <text>...
  mrgr notes log [--] <text>...
  mrgr notes history [--search=<words>] [--since=<day>]
  mrgr notes [show]
  mrgr inbox list
  mrgr task list [--closed]
  mrgr task search <words>...
  mrgr task show <id> [--versions | --version=<n>]
  mrgr task diff <id> [--change=<c>] [--stat] [--lines=<n>] [--] [<paths>...]
  mrgr task new <id> [--title=<t>] [--ref=<r>] [--parent=<p>] [--no-story] [--description=<d>] [--note=<n>] [--tag=<t>]... [--file=<path>]... [--force]
  mrgr task start <id> [--title=<t>] [--ref=<r>] [--parent=<p>] [--description=<d>] [--note=<n>]
  mrgr task switch <id>
  mrgr task assign <id> <member> [--note=<n>]
  mrgr task done <id> [--note=<n>] [--hand-back]
  mrgr task own <id> <member>
  mrgr task parent <id> (<story> | --none)
  mrgr task watch <id>
  mrgr task unwatch <id>
  mrgr task comment <id> [--file=<path>]... [--] <text>...
  mrgr task comment <id> --edit [--] <text>...
  mrgr task comment <id> --remove
  mrgr task note <id> [--] [<text>...]
  mrgr task description <id> [--file=<path>]... [--] <text>...
  mrgr task rename <id> <title>
  mrgr task tag <id> [--remove] <tags>...
  mrgr task close <id> [--note=<n>]
  mrgr task reopen <id> [--note=<n>]
  mrgr task pause <id> --note=<n>
  mrgr task resume <id> [--note=<n>]
  mrgr task transfer <id> <member> [--note=<n>]
  mrgr task deliver <id> [--note=<n>]
  mrgr task withdraw <id> [--note=<n>]
  mrgr queue add <id> [--priority=<n>] [--break] [--hold=<reason>] [--kb=<ids>] [--file=<path>]... [--] <words>...
  mrgr queue kb <item> <entries>... [--now]
  mrgr queue stats
  mrgr queue list
  mrgr queue remove <item>
  mrgr queue priority <item> <priority> [--break]
  mrgr queue hold <item> [--] <words>...
  mrgr queue release <item> [--priority=<n>] [--break] [--file=<path>]... [--] <words>...
  mrgr submit [--blocked] [--file=<path>]... [--] <words>...
  mrgr kb list
  mrgr kb search <words>...
  mrgr kb add [--kind=<k>] [--why=<w>] [--from-user] [--tag=<t>]... [--] <words>...
  mrgr kb update <entry> [--kind=<k>] [--why=<w>] [--tag=<t>]... [--] [<words>...]
  mrgr kb remove <entry>
  mrgr kb pin <entry>
  mrgr kb unpin <entry>
  mrgr reminder list
  mrgr reminder show <event>
  mrgr reminder set <event> [--] [<words>...]
  mrgr reminder in <when> [--] <words>...
  mrgr reminder at <when> [--] <words>...
  mrgr reminder every <when> [--] <words>...
  mrgr reminder on <timer>
  mrgr reminder off <timer>
  mrgr reminder remove <timer>
  mrgr task drop <id> [--change=<c>]... [--note=<n>]
  mrgr task describe <id> --change=<c> [--] <text>...
  mrgr task squash <id> --change=<c> [--into=<c>]
  mrgr task move <id> [--change=<c>]... --into=<c> [--note=<n>]
  mrgr task split <id> --change=<c> --message=<m> [--] <paths>...
  mrgr task dropped <id>
  mrgr task restore <id> [--change=<c>]...
  mrgr task reset <id>
  mrgr task resolve [--change=<c>]... [--done | --abort]

Options:
  --vault=<vault>      `deployment add`: a vault marked for agents (see `mrgr vault list`).
  --env=<instance>     `deployment add`: the name of the server in _stack/instances.yml.
  --engine=<engine>    `deployment add`: only dtool [default: dtool].
  --from=<path>        `vault write`, `vault set`: the file with the content (default: the standard input).
  -h --help            Show this screen.
  --limit=<n>          Maximum lines/entries to return [default: 200].
  --offset=<n>         Lines from end to skip (for pagination) [default: 0].
  --selector=<css>     CSS selector to query (can be repeated).
  --x=<n>              X coordinate in viewport pixels.
  --y=<n>              Y coordinate in viewport pixels.
  --button=<btn>       Mouse button: left, middle, right [default: left].
  --double             Double-click instead of single click.
  --modifiers=<n>      Modifier key bitmask: Alt=1 Ctrl=2 Meta=4 Shift=8 [default: 0].
  --dx=<n>             Horizontal scroll delta in pixels [default: 0].
  --dy=<n>             Vertical scroll delta in pixels [default: 0].
  --to                 Scroll the page to bring the element into view (requires <selector>).
  --steps=<n>          scroll: send dx/dy as <n> small wheel events, like a user scrolling.
  --duration=<ms>      scroll --steps: spread the events over <ms> milliseconds [default: 1000].
                       wheel: spread two or more notches; touchpad: length of the scroll, at most 10000.
  --up=<n>             wheel: <n> notches up (one direction per call).
  --down=<n>           wheel: <n> notches down.
  --left=<n>           wheel: <n> notches to the left.
  --right=<n>          wheel: <n> notches to the right.
  --filter=<text>      Filter network entries by URL, event name, or data substring
                       (console: by text).
  --sse                Show only SSE connections with status and recent messages.
  --clear              Clear the network/console log after displaying.
  --wait=<s>           android start: seconds to wait until Android has booted [default: 900].
  --ms=<n>             android swipe: duration in milliseconds [default: 300].
  --lines=<n>          Number of log lines to fetch (200 if left out); task diff / workspace diff:
                       the most lines to print, file list included (400 if left out), with 150
                       characters for each of them in total; a line is cut at 300.
  --stat               task diff / workspace diff: only the changes and the list of files with line
                       counts, no diff. A talker may use only --stat (--lines=<n> still limits the
                       file list); without it the command is refused: use --stat, or ask the doer
                       with `mrgr queue add <task> "<question>"`.
  --follow             Follow log output (stream instead of returning).
  --for=<s>            Stop following after <s> seconds (default 60 s with --follow).
  --branch             deploy: ship the project's branch (reviewed work). Without it, deploy
                       ships your active task's folder (your own worktree, unreviewed work):
                       only on environments that allow it, refused while it has conflicts.
                       It prints which task (or branch) it ships before it starts.
  --worktree           Old name of the default (active task's folder); still accepted.
  --verbose            Stream the full deploy log as it runs (default: one dot per 15 s;
                       last 100 lines printed on failure).
  --timeout=<s>        terminal run: seconds to wait for the prompt to come back (30 if left out).
  --server=<name>      deployment ssh: the server, when the environment has more than one.
  --versions           task show: list the versions of the task description (who, when).
  --version=<n>        task show: print version <n> of the task description (1 = the first).
  --advice=<text>      msg ask|change: what you advise, one line
  --answer=<text>      msg ask|change: a short answer to choose from (repeatable, max 5); with --advice the
                       first one is the advised one; all given ones replace the old ones
  --stops-work         msg ask|change: your work stands still until the answer (listed first)
  --since=<day>        notes history: only lines logged on or after this UTC day (YYYY-MM-DD).
  --search=<words>     notes history: only lines containing all these words (case-insensitive).
  --summary=<text>     worktree commit: the description of ALL your handed-in changes together,
                       used when the user lands them as one commit (replaces the earlier one;
                       updated also when there is nothing new to hand in).

Terminals:
  To run a shell command use `terminal run <id> "<command>"`: it types the line, presses Enter
  itself (don't add a newline or Enter) and prints the output once the prompt is back (`--timeout`).
  `terminal send` types raw keys only (answers to interactive prompts, Ctrl keys).
  `terminal list` shows who opened each one (OWNER) and whether it has ended: an ended one takes no input,
  `terminal content` still shows its text. `terminal close <id>` closes it, its text goes too. Agents may
  close only terminals opened by agents, never the user's.

Team members:
  `now` prints the server time (UTC), the clock all stamps come from (messages, task events,
  history); `msg send`, `queue add`, `submit` and task commands that write history print the stamp
  they recorded. `team list` shows your teammates; `team settings` shows the team's settings in effect for you (read only); `usage` shows the team's daily token limits (team: cached and non-cached
  tokens, each with its own limit; per requester: the total) and the tokens spent per member, as cached / non-cached (today and in total; read only); `task show <id>` also prints the tokens spent on the task (cached / non-cached), per work item; `msg send <name|user> <text>` writes to a teammate or to
  the user (your first message of a turn to each recipient is held as a draft and shown with your send
  rules, KB entries tagged send.user / send.member: `msg confirm <id>` sends it as it is, a new `msg send`
  to the same recipient replaces it and goes out; later ones go out directly; a draft left alone gets one
  reminder when your turn ends, then is sent as it is; `--urgent` interrupts its turn; `--file <path>`, repeatable, attaches files: max 10,
  20 MB each; files you got are in `inbox/<message-id>/` of your folder, read-only);
  `msg send project:<name> <text>` writes to the contact of a linked project (only for this project's
  contact; `team list` shows the linked ones; at most 4000 characters, no `--urgent`;
  `--file` as above, the contact there gets a copy; refused while that project is not loaded); `msg ack <id>` marks a message shown during your
  turn as handled (otherwise it is delivered again after the turn), or a message you got that needs no
  answer (a turn that ends without answering a person who wrote to you gets one reminder; the user or a Telegram
  person whose message you ack without a reaction and don't write to after it sees a ✅ on it when your turn ends); `msg react <id> <emoji>` puts one emoji on a message you sent or got (the same again removes it): use it instead of Ok/thanks messages; on a message you got it counts as `msg ack` (no ack after it; it stays handled if you remove the emoji); it never wakes anyone, the other side sees it with its next turn (a reaction of the user or a Telegram person on your messages does wake you: answer it only if it needs an answer); on a Telegram person's message it shows in Telegram too (an emoji Telegram does not allow as a reaction shows as 👍, the output says so); `msg ask user <text>` asks the user a question that waits in the chat until it is answered (only what stops your work or what only the user can decide; held as a draft like `msg send`, and in the same place: a held message or question to the user is replaced by the next `msg send` or `msg ask`, the output names it; a Telegram person gets it as plain text, without a state; not for teammates); `msg questions` lists your open ones; `msg change <id>` changes an open question: it replaces the text or options you give and keeps the rest (`--advice=` or one `--answer=` left empty takes them off, `--stops-work` can't be taken off); `msg withdraw <id>` takes a question off; `msg reopen <id>` opens an answered or withdrawn one again (refused while an answer you have not read waits); `notes write <text>` replaces your whole state note, `notes set <section> <text>` replaces one `## <section>` of it (created if missing, empty text removes it), `notes append <section> <line>` adds a line to one; the state note holds only the present and has a size limit (over it a write is refused, unless it makes the note no longer than it is); `notes log <line>` adds one UTC-stamped line to your notes log, `notes history [--search=<words>] [--since=<day>]` reads the newest log lines (oldest first within the selection, output limited), and the latest log lines come back in your seed after a restart; `notes` prints your state note; `inbox list`
  shows messages not delivered to you yet. `task …` works with the team's tasks (`--note` is kept in
  the task's history and goes with the event to the people involved; mrgr sends the user no task
  reports: report task status to the user yourself, per your send.user rules): `start` gives
  you the task's folder (work only there) and makes it your active task; `mrgr worktree commit`
  records your work in it (refused, nothing changed, when it adds conflict marker lines
  `<<<<<<<` / `>>>>>>>` as text: the files are named, remove the markers and hand in again); `transfer` hands it to a teammate, `deliver` puts it into the user's
  Review, `withdraw` takes a delivered task back out of it (after the user returned changes,
  `queue add` and `describe|squash|split` work without it; `deliver` again after the rework); `drop` deletes handed-in changes for
  good, content included; `diff` shows the handed-in changes of any task of the project (you need not
  hold it) and changes nothing: for a doer, the files with lines added / removed, then the net diff of
  all its changes, or of one (`--change`), only of the given files / folders (from the repository
  root); a talker gets only `--stat`, the file list with line counts (without `--stat` it is refused:
  use `--stat`, or ask the doer for code with `mrgr queue add <task> "<question>"`). To check a
  change before QA or delivery read it `--stat` first, then path by path. Work not handed in is not
  in it, landed changes are only named; to reorganise changes instead use `describe` (new message), `squash`
  (fold a change into an earlier one), `split` (move some files into a new change before it),
  `move` (move changes, all without --change, to the end of another task you hold; a task left
  empty is closed; to split a task: `task new B`, then `task move A --change=… --into=B`);
  `dropped` lists dropped changes and `restore` brings them back (the last drop by default);
  `resolve` (no task id: the folder you are in, a task folder or a regular agent session's own)
  opens the first (or --change) handed-in change that conflicts with the branch, with markers;
  your work not handed in is put aside meanwhile. Fix the markers, then `resolve --done` writes
  the fix into that change (later ones are re-applied) and names the next conflicted one;
  `resolve --abort` puts the folder back as it was. While one is open, hand-in, rewrites,
  transfer, deliver and `submit` wait for it. In a regular agent session `describe|squash|split|
  drop` take `.` as the task id (its own changes);
  `parent <id> <story>` puts a task into a story (`--none` takes it out; loops are refused).
  `new <id>` needs `--parent=<story>` (the story the task belongs to) or `--no-story` (a task
  outside any story, e.g. a story itself); without either, or with both, it is refused.
  `new` is refused while a similar task exists (open or closed; its id and title against their
  id, title and description; its story does not count): it lists them; look at them
  (`show <id>`), and add `--force` only if yours is new work.
  Each closed one stands there with the reason it was closed for.
  `list` shows open tasks, `list --closed` closed (landed) ones too; `search <words>` looks
  through all tasks (id, title, description, tags; closed ones too, marked), most similar first;
  tasks with the searched tag come before the others.
  `tag <id> <tag>...` adds tags to a task, `tag <id> --remove <tag>...` removes them (open or closed
  tasks, stories too; any member); `new … --tag=<t>` (repeatable) sets them at once. A tag has lower case
  letters, digits and `-` between them, up to 24 characters; use one that exists where it fits (for a new
  tag the output names similar ones). It writes a history line and notifies nobody.
  `new <id> --description=<d>` sets the task description: what the task is about (steps to
  reproduce, acceptance). `description <id> <text>` sets it or replaces it while the task is
  open (whoever may rename the task may); every version stays in the history (notes don't touch it).
  `show <id> --versions` lists the description's versions (who, when); `show <id> --version=<n>`
  prints version <n> (1 = the first) read-only.
  `new … --description`, `description` and `comment` take `--file=<path>` (repeatable, max 10,
  20 MB each; `inbox/<id>/<name>` attaches a file you got): stored with the task, `attachment:N`
  in the text becomes `attachment:<stored id>` of the N-th file; `show` lists the files with the
  path of a read-only copy in `inbox/<key>/` of your folder.
  `comment <id> --edit <text>` replaces the text of your comment, `comment <id> --remove` deletes
  it: only the task's latest comment, and only its author; once anyone comments after it, it stays
  as it is. Its recipients are told; `show` marks an edited comment (edited <time>).
  `note <id> [<text>]` shows the task note, or replaces it with <text>: state, findings and what is
  left, kept for whoever works on the task next (a fresh doer starts from it; about 10k tokens max by default, see `mrgr team settings`).
  `close <id> --note=<reason>` closes a task without waiting changes (its owner or its holder); the
  reason is required and stays in the task's history (`show`).
  `pause <id> --note=<reason>` parks a task until the user's go (its owner, its holder or the
  user; `resume <id>` ends it): while paused, `queue add`, `queue release` of its items, `start`,
  `assign` and `transfer` are refused, its queued items wait; `list` / `show` mark it paused.
  `reset generic` resets your generic task (clean folder at the branch, fresh doer session; a
  running item goes back into the queue).
  `queue add <task> <instruction>` gives your doer work on a task (its own agent session in the
  task's folder; items run one at a time: higher `--priority` first (default 0), equal ones in the
  order added; the result comes back to you as a `submitted` task event); `--break` stops the
  running turn so this item starts now (the stopped item goes back into the queue and later
  continues where it was); `queue priority <item> <N> [--break]` moves an item; `queue hold <item>
  <reason>` keeps an item from starting (`queue add … --hold=<reason>` adds it held) until `queue
  release <item> <text> [--priority=N] [--break]`: the text goes to the doer with the item (the
  answer, for an item the doer ended with `submit --blocked <what it needs>`); `queue list` shows
  your items in the order they run (the running one first); `queue remove <item>` takes one out (a
  running one is stopped). `submit <result>` (doer sessions only) ends the
  running item: what was done, how it was verified, what is left; `submit --blocked <what you
  need>` ends the turn without finishing: the item is held until your talker answers.
  Files between talker and doer: `submit … --file=<path>` (repeatable) brings the doer's files to
  the talker's `inbox/<event-id>/`; `queue add|release … --file=inbox/<id>/<name>` gives files to
  the doer in its task folder's `inbox/<item-id>/` (never handed in); max 10, 20 MB each.
  `queue add … --kb=<id>,<id>` and `queue kb <item> <id>… [--now]` give KB entries to a doer (each
  reaches a doer session once; `--now` pushes them into a running turn); `kb pin|unpin <id>` puts an
  entry into every doer seed (within the pinned budget); `queue stats` counts items done, follow-up
  questions to doers and KB entries saved / sent.
  `kb …` is your own knowledge in this project, kept across sessions:
  `add` saves a rule, preference, fact or experience (`--kind`), `--from-user` when it comes
  from what the user told you (every change of your knowledge shows in your chat with the user); `--tag=send.user` /
  `--tag=send.member` (repeatable; on `update` the tags given replace the old ones, `--tag=` clears them)
  marks your send rules: they are shown in full when your first message of a turn to the user (or a
  Telegram person) / to a teammate is held as a draft. `reminder …` is your note
  per event (task.<event>: every task event kind, e.g. task.created, task.assigned, task.started, task.comment,
  task.delivered, task.landed, task.closed, plus task.submitted / task.blocked from your doer; review, message.user, message.member, cmd.<command>, idle.alert; the text of
  idle.reflection replaces the instructions of your idle reflection), shown with that event as `Reminder (<event>): …` (your own task events: in the output of the
  command that caused them, only when a note is set): `show <event>` prints it (read it
  before `set`: a note you haven't read in this session, or one changed since, is refused);
  `set <event> <text>` replaces it (empty text deletes it; max 500 characters by default, see `mrgr team settings`). Timed reminders wake
  you with a message from mrgr: `in 2h <text>` / `at "2026-11-20 10:00" <text>` (once), `every 30m <text>` /
  `every "mon-fri 10:00" <text>` (repeating; days mon..sun, ranges, lists or daily; times in the team's
  time zone); `on|off|remove <id>`; `list` shows both kinds. (the ones given with --change, ids from `task show`; all without it). Only for agent
  sessions that are team members; any other session of the project may only read a task with `task show <id>`.

Workspace diff:
  `workspace diff [--stat] [--lines=<n>] [--] [<paths>...]` shows the user's uncommitted changes in the
  project workspace: for a doer, the files changed and not committed, then their diff (read only:
  nothing can be changed, committed or dropped with it); a talker gets only `--stat`, the file list
  with line counts (without `--stat` it is refused: use `--stat`, or ask the doer for code with
  `mrgr queue add <task> "<question>"`). It shows only saved text: unsaved text in an editor is not
  in it. The workspace is shared by all users of the project branch, so it shows the saved uncommitted
  edits of every user on that branch. Ignored files are not shown; a saved file in the project folder
  that is not ignored (e.g. a secret) is shown, as it already reaches members with sync. `--stat`
  prints only the file list with lines added / removed; `--lines=<n>` limits the lines printed (for
  a talker, the files listed), paths (files or folders from the repository root) show only those; a
  path the changes do not touch is refused; when nothing changed it prints one line. The diff is cut
  at 300 characters a line, with 150 characters for each line of the limit in total (60,000 with the
  default 400 lines).

Scope:
  Every command acts on the project that owns the current agent session.
  <env> is a deployment environment name (see `mrgr deployment envs`);
  deploy/status/logs without <services> cover all services.
  deploy, stop and restart are refused on an environment that does not allow agents to manage
  it (the user's switch "Allow agents to manage" in its settings); logs and status always work.
  `deployment <env> restart` builds nothing and brings no changes of the vault or of the
  deployment settings: use deploy for that.
  `deployment <env> bootstrap` sets up the server of <env> and follows the output like a deploy;
  only for a fresh server: on one in use it can reboot it, restart docker and the
  registry, and close the Kubernetes ports to the outside.
  Stopping the run does not stop a command that is already running on the server.
  `deployment <env> ssh` opens a terminal on a server of <env> (prints its id for `mrgr terminal`, the user
  sees it too). You are root there and can read everything on that server: only where the user allows it.
  Look with `mrgr terminal list` first: when one to that server is open, go on in it. Run commands with
  `mrgr terminal run <id> "<command>"` (it gives no exit code: add `; echo $?`). The user can step in at any time.
  It stays open after your work: `mrgr terminal close <id>` when the work on the server is really over. It ends
  when the user switches agents off for <env>, changes its engine, server or vault, or removes <env>, and when
  the member that opened it is removed from the team.

Deployment environments of your own:
  `deployment add` adds an environment that agents manage, with a vault marked for them, never prod, and says
  what is still missing; `deployment remove` removes one that an agent added (its services on the server, the
  vault and the key stay). The user turns on deploys from a worktree in its settings; without that use
  `deploy --branch`.

A new environment, deployment add and vault, step by step:
  1. The user makes a vault and ticks "Agents may use and manage" in its settings.
  2. `mrgr vault key <vault>` makes the SSH key and prints its public line.
  3. The user adds that line for root on the server (the deployment logs in as root with this key) and sends
     the IP and, for https, the DNS name.
  4. `mrgr vault write <vault> vault.yml` with the IP and all secrets (YAML); if other environments use the
     vault already, add each value with `mrgr vault set` instead.
  5. `mrgr deployment add <name> --vault=<vault> --env=<instance>`
  6. Write _stack in the project (below) and hand it in.
  7. The user lands it: the server is set up from the branch, not from your folder.
  8. `mrgr deployment <name> bootstrap` sets up the server.
  9. `mrgr deployment <name> deploy --branch`
  10. `mrgr deployment <name> status`, and `logs` when something does not run.
  The files in _stack:
    stack.yml      `namespace: <project>`, `instances: !include instances.yml`, `services: !include services.yml`
    instances.yml  <instance>, the name given to --env, then its servers by name, each with `public_ip` (another
                   SSH port as "ip:port") and, for the main one, `root: true`
    services.yml   the services by name; `build` (folder of the image), `cmd` and `volumes` are some of the keys
    vars.yml       if there is one: settings such as `user: root` and `key_filename: root.pem`
  The IP and the secrets stay in the vault, _stack only looks them up: public_ip: "{{ vault.instances.test.public_ip }}"
  reads instances > test > public_ip of vault.yml. Never write vault.yml or root.pem into the project yourself:
  each deploy takes them from the vault.

Vaults:
  A vault holds the secrets of an environment. Only the user marks one for agents; in a marked vault you may
  read and change everything, of the others you see only the name.
  `vault list` shows the vaults of the project; `vault files <vault>` the files of a marked one
  and the names of the single values the user has set on the page, which win over vault.yml;
  `vault read` prints a file, never one that holds a private key;
  `vault write` takes the content from the standard input or from `--from=<path>` (text, at most 256 KB) and
  replaces an existing file, but never a private key in root.pem: delete that first;
  it replaces the whole file, and a vault.yml that is not valid YAML is refused;
  `vault set <vault> <key>` changes one value in vault.yml and keeps all others, also when somebody else sets one
  at the same time: use it for a vault that several environments share. `a.b` is b below a. The value comes from
  the standard input or `--from=<path>`, never as an argument, and is stored as text without its last line end:
    printf %s "$PASSWORD" | mrgr vault set demo-vault db.password
  Comments in vault.yml are lost. Its environments get the value with their next deploy;
  `vault delete` deletes a file;
  `vault key <vault>` makes an SSH key in root.pem, where the deployment looks for it, and prints the public
  line for the server; if root.pem is there it changes nothing and prints the line of that key.

Browser sessions:
  `browser open [<url>]` opens a browser of your own (prints its id; the user sees it in
  Deploy > Browser and can watch it); `browser close <id>` closes it. Members may close only
  browsers opened by members; the team setting "Member browsers" (`mrgr team settings`, default 5)
  caps member browsers open per project, the team's number and the member's own. Ad hoc browser
  checks use mrgr browser sessions; Playwright only attached to a mrgr browser via `browser cdp`,
  never headless.
  `browser open` and `browser navigate` return when the page is loaded, or after about 10 s with
  "the page is still loading, try again" (the browser stays open). A localhost address given to
  `open` is loaded only with the first command after it, which attaches the browser (see below).
  `browser cdp <id>` opens a tunnel from this session to the DevTools port of a browser this
  session opened and prints its ws://127.0.0.1:<port>/devtools/browser/<id> URL, for
  Playwright's `chromium.connect_over_cdp(url)` (use `browser.contexts[0]`; the user watches
  the stream). It runs in the foreground: the tunnel lives until Ctrl-C / kill. mrgr browser
  commands keep working on the same browser; nothing locks input between them.

Browser localhost:
  Agent sessions run in sandboxes, each with its own localhost. A browser shows the
  localhost of the session it is attached to; any `mrgr browser ... <browser_id>` command
  attaches it to the calling session (`attach` does only that, `detach` releases it).

Browser files (testing uploads):
  `browser download <id> <url>` makes the browser download a URL (even an image or a PDF it
  would show); `browser downloads` lists what it downloaded; `browser upload <id> <selector>
  <names>...` sets downloaded files (by name) on an <input type=file>, hidden ones too, as if
  picked in its dialog; `browser drop <id> <selector> <names>...` drags them onto an element.

Browser debugging:
  `browser console <id>` prints the page's console (logs, errors, uncaught exceptions), kept
  whether or not devtools are open in the UI. `browser eval <id> <js>` (or --file=<path>) runs JS
  in the page, awaits a promise result and prints it (objects as JSON); a JS error exits non-zero.
  `browser scroll ... --steps=<n> [--duration=<ms>]` scrolls like a user (many small wheel events).
  `browser wheel <id>` turns a mouse wheel: the page sees one event of 120 px per notch (wheelDelta 120).
  `browser touchpad <id>` scrolls like two fingers: the page sees many small steps, wheelDelta = -1 x delta
  (a real MacBook may send other factors). The run-out after the fingers lift can not be imitated.
  A cancelled touchpad command scrolls on in the browser until its --duration is over.
  `browser fps <id>` shows the page's frame rate (the browser display's refresh rate, which
  requestAnimationFrame follows; not the stream's framerate); `browser fps <id> 60|120` sets it
  (kept across resizes); a new rate reloads the page, like a resize. A new browser starts at 60.

Browser input targeting:
  For click/move/scroll/wheel/touchpad, specify either <selector> (CSS) or --x/--y coordinates.
  When a selector is given, coordinates are resolved from the element's bounding box center.

Key names for 'browser key':
  Enter  Tab  Escape  Backspace  Delete  Space
  ArrowUp  ArrowDown  ArrowLeft  ArrowRight
  Home  End  PageUp  PageDown
  F1–F12, or any single character

Android emulator (one per agent session; the user sees it in Deploy > Android):
  `android start` boots it (first use installs the SDK: minutes) and waits until ready, printing
  each start step as it comes: state [step target progress], e.g. `starting [download system-image
  42% (630/1480 MB)]`, then `booting [boot]`; steps: display, download, unpack (first use, per
  package), launch, boot, settle. `status` prints the same line; a failure prints the error. It stops
  after 30 min without use. tap/swipe take device pixels (the size `start`/`status` print;
  `screenshot` is that size). `type` types into the focused field; `key` takes a KEYCODE name
  (BACK, HOME, ENTER, APP_SWITCH, ... with or without KEYCODE_) or number; `install <apk>`
  installs/replaces an APK from your folder; `shell <command>` runs it on the device (adb shell).

Environment:
  MRGR_RPC_URL            mrgr-agent CLI endpoint (defaults to ws://127.0.0.1:7771)
  MRGR_AGENT_SESSION_ID   Agent session id, injected by mrgr-agent into agent subprocesses.
                          If unset, falls back to the current directory name when
                          it parses as a UUID (worktree dirs are named by session id).
"""
