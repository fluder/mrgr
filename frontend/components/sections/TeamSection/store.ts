import { comparer, reaction } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { markdownPreviewText } from "@/utils/plain_text";
import { appStore } from "@/app_store";
import { unsavedGuard } from "@/components/toolkit/UnsavedGuard/store";
import type { ProjectTeamStore, ProjectMemberStore } from "@/app_store/agent";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import { t } from "@/i18n";
import { waitsOnPause } from "@/components/AgentPane/team/member";

// Title as shown on the board; id if untitled.
export const taskTitle = (task: TeamTaskData) => task.title || task.id;

// Board preview of a member's state note: the first 200 characters of its plain text.
const NOTE_PREVIEW = 200;
export const notePreview = (note: string) => {
    const text = markdownPreviewText(note);
    // A note of signs only still needs something to click.
    if (!text) return "…";
    return text.length > NOTE_PREVIEW ? text.slice(0, NOTE_PREVIEW).trimEnd() + "…" : text;
};

// Display name of a task party (member id, "user" or "mrgr").
export function partyName(team: ProjectTeamStore, party: string | null | undefined): string {
    if (!party) return "—";
    if (party === "user") return t("team_you");
    if (party === "mrgr") return "mrgr";
    return team.members.find(m => m.member_id === party)?.name ?? party;
}

// A task with the tasks of the same list that belong to it (a story and its tasks).
export type SearchableList = "open" | "closed";

// Where a story is shown on the board: a list ("now", "open", "closed") or a member card ("card:<member id>").
const storyKey = (place: string, storyId: string) => `${place}:${storyId}`;

export interface TaskNode {
    task: TeamTaskData;
    children: TaskNode[];
}

// Nests each task under its parent when the parent is in the same list; list order is kept.
export function taskTree(tasks: TeamTaskData[]): TaskNode[] {
    const nodes = new Map(tasks.map(task => [task.id, { task, children: [] as TaskNode[] }]));
    const roots: TaskNode[] = [];
    for (const node of nodes.values()) {
        const parent = node.task.parent ? nodes.get(node.task.parent) : undefined;
        (parent ? parent.children : roots).push(node);
    }
    return roots;
}

export interface MemberCard {
    member: ProjectMemberStore;
    active: TeamTaskData | null;
    // Other tasks the member holds (not the active one).
    held: TeamTaskData[];
}

// Team board: the project's tasks grouped by what they wait for; or one task opened from it.
export class TeamSectionStore {
    expandedMembers: Set<string> = new Set();
    // A story's collapsed state is saved in the project (TeamTask.collapsed): the same in every place and on every device.
    // Places (a list, a member card) only key the "show closed" state below; keys are `${place}:${storyId}` (see storyKey).
    // Live stories that also show their closed tasks (hidden by default).
    storiesShowingClosed: Set<string> = new Set();
    closedOpen: boolean = false;
    // Short notice when saving a story's collapsed state failed (the state was reverted).
    collapseNotice: string | null = null;
    // Collapsed states still being saved, and the number of saves in flight, by story id.
    pendingCollapsed: Map<string, boolean> = new Map();
    collapseSaves: Map<string, number> = new Map();
    // Search text per searchable list (Open, Closed).
    listQueries: Record<SearchableList, string> = { open: "", closed: "" };
    // 'Now' shows the members (team) or just the tasks they work on (tasks).
    nowMode: "team" | "tasks" = "tasks";
    // Scroll offset of the board's scroller, kept while a task page is open (restored when the board mounts).
    boardScroll: number = 0;
    // Members' state notes by member id; re-read when a member's state or task changes.
    notes: Map<string, string> = new Map();
    // Member whose full note is open in the dialog.
    noteMemberId: string | null = null;
    private disposeNotes: () => void;

    constructor() {
        initComponentStore(this, { disposeNotes: false });
        this.disposeNotes = reaction(
            () => (this.team?.members ?? []).map(m => `${m.member_id}:${m.state}:${this.activeTaskId(m)}`).join("|"),
            () => this.loadNotes(),
            { fireImmediately: true },
        );
        // Opening a task (board, search, agent pane link...) shows it: its collapsed ancestor stories open (saved like a click on the caret).
        reaction(
            () => this.team && appStore.state.teamTaskId && this.tasks.some(x => x.id === appStore.state.teamTaskId) ? appStore.state.teamTaskId : null,
            (id) => this.expandAncestors(id),
            { fireImmediately: true },
        );
        // The opened task is the agent context's task (needs backend support, see isShareableKind).
        // Only opening another task changes the context; a later rename just refreshes an attached chip.
        reaction(
            () => this.openedTask ? { id: this.openedTask.id, label: taskTitle(this.openedTask) } : null,
            (task, prev) => {
                if (!task) return;
                if (task.id !== prev?.id || appStore.state.isContextRef({ type: "task", id: task.id })) appStore.state.setActiveContext("task", task);
            },
            { fireImmediately: true, equals: comparer.structural },
        );
    }

    expandAncestors(id: string | null) {
        const team = this.team;
        if (!id || !team) return;
        const byId = new Map(team.tasks.map(x => [x.id, x]));
        for (let p = byId.get(id)?.parent; p; p = byId.get(p)?.parent) {
            this.setCollapsed(p, false);
        }
    }

    dispose() {
        this.disposeNotes();
    }

    async loadNotes() {
        const team = this.team;
        if (!team) return;
        for (const member of team.members) {
            const note: string = await team.read_note(member.member_id);
            this.notes.set(member.member_id, note.trim());
        }
    }

    note(memberId: string): string {
        return this.notes.get(memberId) ?? "";
    }

    get noteMember(): ProjectMemberStore | null {
        return this.team?.members.find(m => m.member_id === this.noteMemberId) ?? null;
    }

    setBoardScroll(top: number) {
        this.boardScroll = top;
    }

    get mobileIndex() { return appStore.state.teamMobileIndex; }

    setMobileIndex(i: number) {
        appStore.state.teamMobileIndex = i;
    }

    showNote(memberId: string | null) {
        this.noteMemberId = memberId;
    }

    // Board <-> task page drops the page's unsaved form (new task, comment): ask first.
    showTask(id: string | null) {
        if (id === appStore.state.teamTaskId) return;
        unsavedGuard.guardLeave(() => appStore.state.showTeamTask(id));
    }

    get team(): ProjectTeamStore | null {
        return appStore.agent.team;
    }

    get tasks(): TeamTaskData[] {
        return this.team?.tasks ?? [];
    }

    get liveTasks(): TeamTaskData[] {
        return this.tasks.filter(x => !x.closed);
    }

    get openedTask(): TeamTaskData | null {
        const id = appStore.state.teamTaskId;
        return id ? this.tasks.find(x => x.id === id) ?? null : null;
    }

    // The task of the member's running doer item (queued/held items don't count).
    doerRunningTask(memberId: string): string | null {
        return (this.team?.queue ?? []).find(i => i.member === memberId && i.state === "running")?.task ?? null;
    }

    // The member's active task: the one its doer runs right now, else the one the member itself works on.
    activeTaskId(member: ProjectMemberStore): string | null {
        return this.doerRunningTask(member.member_id) ?? member.active_task ?? null;
    }

    // Held tasks that are their holder's active task, with whether the holder is working on it right now
    // ("working") or idle ("idle"); other tasks aren't in the map.
    get activeTaskStates(): Map<string, "working" | "idle"> {
        const map = new Map<string, "working" | "idle">();
        for (const m of this.team?.members ?? []) {
            const id = this.activeTaskId(m);
            if (id && this.tasks.some(x => x.id === id && x.holder === m.member_id)) {
                map.set(id, m.state === "working" || this.doerRunningTask(m.member_id) === id ? "working" : "idle");
            }
        }
        return map;
    }

    // Tasks some member works on right now (their active task).
    get active(): TeamTaskData[] {
        const ids = new Set((this.team?.members ?? []).map(m => this.activeTaskId(m)).filter(Boolean));
        return this.liveTasks.filter(x => ids.has(x.id));
    }

    // Tasks queued on members but not running now (the queue's own order, queued before held ones), each with the
    // member it is queued on and whether that item is held / blocked. One row per task (first item wins), and no
    // task that is paused or already in Now (some member's active task).
    get queued(): { id: string; task: TeamTaskData; member: string; held: "held" | "blocked" | null }[] {
        const out: { id: string; task: TeamTaskData; member: string; held: "held" | "blocked" | null }[] = [];
        const seen = new Set((this.team?.members ?? []).map(m => this.activeTaskId(m)).filter(Boolean));
        for (const state of ["queued", "held"]) {
            for (const i of this.team?.queue ?? []) {
                if (i.state !== state || seen.has(i.task)) continue;
                const task = this.liveTasks.find(x => x.id === i.task);
                if (!task || waitsOnPause(i.state, task)) continue;
                seen.add(i.task);
                out.push({ id: i.id, task, member: i.member, held: state === "held" ? (i.blocked ? "blocked" : "held") : null });
            }
        }
        return out;
    }

    get memberCards(): MemberCard[] {
        return (this.team?.members ?? []).map(member => {
            const mine = this.liveTasks.filter(x => x.holder === member.member_id);
            const active = mine.find(x => x.id === this.activeTaskId(member)) ?? null;
            return { member, active, held: mine.filter(x => x !== active) };
        });
    }

    // Live tasks: delivered ones included (tagged as delivered), held ones included (their holder shown);
    // paused ones included. Stories show all their live tasks.
    get open(): TeamTaskData[] {
        return this.liveTasks;
    }

    // Closed tasks by their story, for live stories on the board (they stay in the story, not in Closed).
    get closedByStory(): Map<string, TeamTaskData[]> {
        const byId = new Map(this.tasks.map(x => [x.id, x]));
        const map = new Map<string, TeamTaskData[]>();
        for (const x of this.tasks) {
            const parent = x.closed && x.parent ? byId.get(x.parent) : undefined;
            if (parent && this.onBoard(parent)) map.set(parent.id, [...map.get(parent.id) ?? [], x]);
        }
        return map;
    }

    closedOf(storyId: string): TeamTaskData[] {
        return this.closedByStory.get(storyId) ?? [];
    }

    // A story's closed tasks with everything under them, as a tree (shown when the story shows closed).
    closedTree(storyId: string): TaskNode[] {
        const ids = new Set(this.closedOf(storyId).map(x => x.id));
        for (let added = true; added;) {
            added = false;
            for (const x of this.tasks) {
                if (x.closed && !ids.has(x.id) && x.parent && ids.has(x.parent)) { ids.add(x.id); added = true; }
            }
        }
        return taskTree(this.tasks.filter(x => ids.has(x.id)));
    }

    // Closed tasks not under a live story on the board (closed stories with their tasks, closed standalone
    // tasks); newest first.
    get closed(): TeamTaskData[] {
        const byId = new Map(this.tasks.map(x => [x.id, x]));
        const inStory = (x: TeamTaskData): boolean => {
            const parent = x.parent ? byId.get(x.parent) : undefined;
            return !!parent && (this.onBoard(parent) || (parent.closed && inStory(parent)));
        };
        return this.tasks.filter(x => x.closed && !inStory(x)).reverse();
    }

    isExpanded(memberId: string): boolean {
        return this.expandedMembers.has(memberId);
    }

    isCollapsed(storyId: string): boolean {
        return this.pendingCollapsed.get(storyId) ?? this.tasks.find(x => x.id === storyId)?.collapsed ?? false;
    }

    toggleMember(memberId: string) {
        if (this.expandedMembers.has(memberId)) this.expandedMembers.delete(memberId);
        else this.expandedMembers.add(memberId);
    }

    toggleStory(storyId: string) {
        this.setCollapsed(storyId, !this.isCollapsed(storyId));
    }

    // Optimistic: pendingCollapsed wins over TeamTask.collapsed (the row renders in the same frame) while the save goes on.
    // The streamed task is never edited: the server streams each save's value back, so after fast clicks the older values
    // would replay. A call's patches arrive before its response, so once the last save for a story returns, the streamed
    // value is current and the pending one is dropped -- after an error this is the revert.
    setCollapsed(storyId: string, collapsed: boolean) {
        const team = this.team;
        if (!team || this.isCollapsed(storyId) === collapsed) return;
        this.collapseNotice = null;
        this.pendingCollapsed.set(storyId, collapsed);
        this.collapseSaves.set(storyId, (this.collapseSaves.get(storyId) ?? 0) + 1);
        team.task_collapse(storyId, collapsed)
            .catch(() => this.showCollapseNotice())
            .finally(() => this.collapseSaved(storyId));
    }

    showCollapseNotice() {
        this.collapseNotice = t("team_collapse_failed");
    }

    collapseSaved(storyId: string) {
        const left = (this.collapseSaves.get(storyId) ?? 1) - 1;
        if (left > 0) {
            this.collapseSaves.set(storyId, left);
            return;
        }
        this.collapseSaves.delete(storyId);
        this.pendingCollapsed.delete(storyId);
    }

    dismissCollapseNotice() {
        this.collapseNotice = null;
    }

    toggleShowClosed(place: string, storyId: string) {
        const key = storyKey(place, storyId);
        if (this.storiesShowingClosed.has(key)) this.storiesShowingClosed.delete(key);
        else this.storiesShowingClosed.add(key);
    }

    toggleClosed() {
        this.closedOpen = !this.closedOpen;
    }

    showsClosed(place: string, storyId: string): boolean {
        return this.storiesShowingClosed.has(storyKey(place, storyId));
    }

    setNowMode(mode: "team" | "tasks") {
        this.nowMode = mode;
    }

    setListQuery(list: SearchableList, query: string) {
        this.listQueries = { ...this.listQueries, [list]: query };
    }

    // A list filtered by its search (id, title, tags, holder; case-insensitive). Matching tasks keep their
    // story (ancestors in the list) and, when a story matches, its tasks. matches = tasks that matched.
    searchList(list: SearchableList, tasks: TeamTaskData[]): { tasks: TeamTaskData[]; matches: number } {
        const q = this.listQueries[list].trim().toLowerCase();
        if (!q) return { tasks, matches: tasks.length };
        const team = this.team;
        const hit = (x: TeamTaskData) => [x.id, `#${x.id}`, x.title, ...(x.tags ?? []), x.holder && team ? partyName(team, x.holder) : ""]
            .some(s => (s ?? "").toLowerCase().includes(q));
        const byId = new Map(tasks.map(x => [x.id, x]));
        const matched = tasks.filter(hit);
        // Matches with everything under them...
        const keep = new Set(matched.map(x => x.id));
        for (let added = true; added;) {
            added = false;
            for (const x of tasks) {
                if (!keep.has(x.id) && x.parent && keep.has(x.parent)) { keep.add(x.id); added = true; }
            }
        }
        // ...and the stories above them.
        for (const x of matched) {
            for (let p = x.parent ? byId.get(x.parent) : undefined; p && !keep.has(p.id); p = p.parent ? byId.get(p.parent) : undefined) keep.add(p.id);
        }
        return { tasks: tasks.filter(x => keep.has(x.id)), matches: matched.length };
    }

    // Whether a task is on the board: every live task is.
    private onBoard(task: TeamTaskData): boolean {
        return !task.closed;
    }
}
