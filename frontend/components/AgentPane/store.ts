import { observable, reaction, runInAction } from "mobx";
import { TEAM_LIST_MIN_PX } from "@/utils/panes";
import { movedOrder, sortByOrder } from "@/components/toolkit/Tabs/order";
import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";
import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { AgentSessionStore } from "@/app_store/agent/AgentSession.generated";
import { ContextRefData } from "@/app_store/agent/ContextRef.generated";
import { QuestionsStore } from "./questions/store";
import { PinsStore } from "./pins/store";
import { AgentToolsStore } from "./tools/store";
import { ContextRef } from "@/app_store/state";
import { isBackendRefKind } from "@/app_store/context_kinds";
import type { ContextRefType } from "@/app_store/agent/ContextRefType.generated";
import { TabSettingsData } from "@/app_store/agent/TabSettings.generated";
import { v4 as uuidv4 } from "uuid";
import { ManagedRepositorySessionStore } from "@/app_store/agent";
import type { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import type { QueueItemData } from "@/app_store/agent/QueueItem.generated";
import type { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import { AttachmentDraft } from "./attachments/store";
import type { AttachmentData } from "@/app_store/agent/Attachment.generated";
import type { ListAnchor, ListMemo } from "@/components/toolkit/VirtualList";
import { joinDraft, splitDraft, trimQuote } from "./quote/text";
import { ChatHistory } from "./history";
import { forgetItemOpen } from "./c.ItemOpen";
import type { PromptEventStore } from "@/app_store/agent/PromptEvent.generated";
import type { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import { t } from "@/i18n";
import { unsavedGuard } from "@/components/toolkit/UnsavedGuard/store";

// Member tabs have ids "member:<member id>"; raw tabs use the agent session id.
export const MEMBER_TAB_PREFIX = "member:";
// An event of the page only, in the history of a chat that waits for its first task: never stored or sent. Without a
// number (`n`), so the history lets it go when the first real message comes instead of keeping it as an older row.
export const FIRST_TASK_KIND = "page:first_task";
const FIRST_TASK_ROW = {
    id: FIRST_TASK_KIND, n: null, sender: "mrgr", recipient: "user", text: "", at: "", kind: FIRST_TASK_KIND, task: "", event: "",
    state: "delivered", reactions: [], attachments: [], context_files: [], context_refs: [], question: null, answer_to: null,
} as unknown as TeamMessageData;
// The line the agent writes when a member of a new team gets the knowledge it was added with. It comes with the start
// of the team, seconds after it, so it says nothing about a task.
const isStartRow = (m: TeamMessageData) => m.sender === "mrgr" && m.kind === "knowledge" && !m.kb
    && /^📌 .+ starts with knowledge( from ".*")? \(add\): /.test(m.text);
export type MemberViewKind = "chat" | "talker" | "doer" | "knowledge";
const TEAM_LIST_DEFAULT_PX = 220;
// Below this pane width the team list overlays the chat instead of sitting beside it.
const NARROW_LAYOUT_PX = 620;

// The overlay list (narrow layout) may cover most of the chat: 160px .. 85% of the pane.
const OVERLAY_MAX_SHARE = 0.85;

export function clampOverlayWidth(width: number, paneWidth: number): number {
    return Math.max(TEAM_LIST_MIN_PX, Math.min(width, paneWidth * OVERLAY_MAX_SHARE));
}

// DraftTabSettings mirrors TabSettingsData but `position` uses undefined to mean
// "not yet overridden by the user" so that null (= pinned to bottom) is never
// confused with "fall through to the server value".
type DraftTabSettings = Omit<TabSettingsData, "position"> & { position: number | null | undefined };


export class AgentPaneStore {
    draftTabSettings = observable.map<string, DraftTabSettings>();
    confirmCloseId: string | null = null;
    tabMenuStore = new ContextMenuStore();
    sessionCreatedCount: number = 0;
    // Where the prompt input puts its cursor after the prompt was changed from outside (a new object per request).
    promptCursorRequest: { pos: number } | null = null;
    // Quotes standing over an input, per tab id (member tabs: "member:<id>"). The draft holds their text too, as sent;
    // this only says which of its leading lines show in the bar, so after a reload they are typed text again.
    draftQuotes: Record<string, string[]> = {};
    readonly questions = new QuestionsStore();
    readonly pins = new PinsStore();
    readonly tools!: AgentToolsStore;
    // Per-session backend-switch errors; catalog-load errors live on the session itself.
    backendErrors = observable.map<string, string>();
    // The member whose message field takes the focus, once.
    messageFocus: string | null = null;

    initializingTabIds: string[] = [];
    activeTabId: string | null = null;

    pendingPromptText: string | null = null;

    // ── Team (PoC) ── member tabs are the same on every branch; open ones are kept per project.
    // Team list open / width are kept in the account; the width is local only while a drag runs.
    private _draggedTeamListWidth: number | null = null;
    // True from a project switch until its remembered tab was restored or the user picked a tab.
    private _restorePending = true;
    private _settingDefault = false;
    memberViews: Record<string, MemberViewKind> = {};
    // View the next member tab switch lands on (instead of Chat); consumed by the first tab change.
    private _tabOpenView: { memberId: string; view: MemberViewKind } | null = null;
    // The doer session picked in a member's Doer view (queue item id); none = the default.
    doerPicks: Record<string, string> = {};
    memberDrafts: Record<string, string> = {};
    teamDialogOpen: boolean = false;
    // Team token usage dialog.
    usageOpen: boolean = false;
    // Width of the whole agent pane (list + chat); 0 until measured.
    layoutWidth: number = 0;

    private _pendingTabSettingsFlush = new Set<string>();
    // A prompt send is in flight (sendPrompt); plain flag, not observable.
    private _sending = false;
    // Files picked in a prompt box, per tab id (member tabs: "member:<id>"). Created on first use;
    // the drafts are observable themselves, the map doesn't need to be.
    private _attachmentDrafts = new Map<string, AttachmentDraft>();
    // Where each member list (chat, talker, doer) was left: stuck to the bottom or scrolled up to an offset. In memory
    // for the session; plain map, the lists read it at mount and write it while scrolling.
    listMemos = new Map<string, ListMemo>();
    // The row at the top of a scrolled-up session tab's view and the px offset into it, per tab id. In memory only; the
    // server keeps the row's index in the history (`position`). Plain map like listMemos.
    scrollPlaces = new Map<string, ListAnchor>();
    // The rows of each chat beyond its live ones: by session id (tabs, member activity) or project and member (member
    // chats). Plain map: each one is observable itself.
    private _histories = new Map<string, ChatHistory<any>>();

    constructor() {
        initComponentStore(this, { draftTabSettings: true, backendErrors: true, questions: false, pins: false, tools: false, _attachmentDrafts: false, listMemos: false, scrollPlaces: false, _histories: false, historyFor: false, chatHistoryFor: false, shownHistory: false, dropHistory: false, dispose: false, attachments: false, _sending: false, tabMenuStore: false });
        this.tools = new AgentToolsStore(this);
        // A session or member that is gone takes its history along. Another project's list is not a removal.
        reaction(
            () => ({ project: this._projectKey, keys: this._historyOwners }),
            (now, before) => {
                if (now.project !== before.project) return;
                const keys = new Set(now.keys);
                before.keys.filter(key => !keys.has(key)).forEach(key => forgetItemOpen(this.dropHistory(key)));
            },
        );
        reaction(
            // The project entity (remembered tab) may arrive after the tabs.
            () => [this.allTabs.length, this.memberTabs.length, this._projectKey, appStore.project.selectedProject?.agent_last_tab],
            () => this.selectDefaultTab(),
            { fireImmediately: true },
        );
        // Another project: drop the previous project's tab, its own is restored below.
        reaction(
            () => this._projectKey,
            () => {
                this._settingDefault = true;
                this.activeTabId = null;
                this._settingDefault = false;
                this._restorePending = true;
                this.selectDefaultTab();
            },
        );
        // Switching to a member tab always shows its Chat: an opened Talker/Doer/Knowledge view is reset.
        reaction(
            () => this.activeTabId,
            (id) => {
                const open = this._tabOpenView;
                this._tabOpenView = null;
                if (!id?.startsWith(MEMBER_TAB_PREFIX)) return;
                const memberId = id.slice(MEMBER_TAB_PREFIX.length);
                // A deliberate open (a queue item click) names the view to show instead of Chat.
                const view = open?.memberId === memberId ? open.view : "chat";
                if (this.memberViews[memberId] && this.memberViews[memberId] !== view || open?.memberId === memberId) {
                    this.memberViews = { ...this.memberViews, [memberId]: view };
                }
            },
        );
        // Remember the user's tab choice per project (the automatic default is not a choice).
        reaction(
            () => this.activeTabId,
            (id) => {
                if (this._settingDefault) return;
                this._restorePending = false;
                if (!id || !this._projectKey) return;
                appStore.project.setAgentLastTab(id);
            },
        );
        // Switching branch (workspace) in a managed project shows that branch's sessions:
        // keep the active tab only if it belongs to the new workspace.
        reaction(
            () => this.currentWorkspace,
            () => {
                // Member tabs are the same on every branch: keep them active.
                if (this.activeTabId && !this.activeTabId.startsWith(MEMBER_TAB_PREFIX)
                    && !this.allTabs.some(t => t.id === this.activeTabId)) {
                    this.activeTabId = null;
                }
                this.selectDefaultTab();
            },
        );
        // Presence (notifications): which agent session this tab shows.
        reaction(
            () => this.activeSessionIdForPresence,
            (id) => appStore.state.setActiveAgentSessionId(id),
            { fireImmediately: true },
        );
        // Notification deep link: switch to the session once its tab is listed.
        reaction(
            () => {
                const req = appStore.state.agentSessionRequest;
                if (!req) return null;
                if (this.allTabs.some(t => t.id === req.id)) return req;
                return this.teamMembers.some(m => m.session_id === req.id) ? req : null;
            },
            (req) => {
                if (!req) return;
                const member = this.teamMembers.find(m => m.session_id === req.id);
                if (member) this.openMemberTab(member.member_id);
                else this.selectClaudeSession(req.id);
                runInAction(() => { appStore.state.agentSessionRequest = null; });
            },
            { fireImmediately: true },
        );
        // A member's chat asked for from elsewhere (end of the setup wizard), once the member is listed.
        reaction(
            () => {
                const req = appStore.state.memberChatRequest;
                return req && this.teamMembers.some(m => m.member_id === req.memberId) ? req : null;
            },
            (req) => {
                if (!req) return;
                this.openMemberTab(req.memberId);
                runInAction(() => {
                    this.messageFocus = req.memberId;
                    appStore.state.memberChatRequest = null;
                });
            },
            { fireImmediately: true },
        );
        this._flushTabSettingsLoop();
    }

    // ── Context ───────────────────────────────────────────────────────────────────

    get contextFilePaths(): string[] {
        return appStore.state.contextFilePaths;
    }

    get contextRefs(): ContextRef[] {
        return appStore.state.contextRefs;
    }

    // Everything attached (files, terminals, browsers, services); the agent reaches live ones through the `mrgr` CLI by id.
    // The refs the backend accepts (files go separately as paths).
    get backendContextRefs(): ContextRefData[] {
        return this.contextRefs
            .filter(r => isBackendRefKind(r.type))
            .map(({ type, id, env, label }) => ({ type: type as ContextRefType, id, env: env ?? null, label }));
    }


    // ── Attachments ───────────────────────────────────────────────────────────────

    attachments(tabId: string): AttachmentDraft {
        let draft = this._attachmentDrafts.get(tabId);
        if (!draft) {
            draft = new AttachmentDraft();
            this._attachmentDrafts.set(tabId, draft);
        }
        return draft;
    }

    // ── Connection ────────────────────────────────────────────────────────────────

    get isConnected(): boolean {
        return appStore.agent.isConnected;
    }

    get isTabInitializing(): boolean {
        return this.initializingTabIds.includes(this.activeTabId!);
    }

    get isStreaming(): boolean {
        return this.activeSession?.is_streaming ?? false;
    }

    get isInitialized(): boolean {
        return (this.activeSession?.flat_history.length ?? 0) > 0 || this.pendingPromptText !== null;
    }

    /** A new session gets its own worktree: wait until the repository has loaded its changes. */
    get canCreateSession(): boolean {
        return this.isConnected && appStore.git.changesKnown;
    }

    canSendMember(memberId: string): boolean {
        const files = this.attachments(MEMBER_TAB_PREFIX + memberId);
        return !files.uploading && (!!this.memberDraft(memberId).trim() || !files.isEmpty);
    }

    get canSendPrompt(): boolean {
        if (!this.activeTabId || this.isTabInitializing) return false;
        const files = this.attachments(this.activeTabId);
        return !files.uploading && (!!this.prompt.trim() || !files.isEmpty);
    }

    // ── Session list ──────────────────────────────────────────────────────────────

    // Managed project: the branch whose workspace is open; null for folder projects.
    get currentWorkspace(): string | null {
        const c = appStore.agent.session.container;
        return c instanceof ManagedRepositorySessionStore ? (c.workspace?.name ?? null) : null;
    }

    // Sessions of the open workspace only: in a managed project every agent session works in
    // its own workspace of one branch, so the pane lists the sessions of the selected branch.
    get agentSessions(): AgentSessionStore[] {
        // Team members' sessions are reached through their member tabs, never as raw tabs.
        const all = (appStore.agent.session.project?.agent_sessions ?? []).filter(s => !s.member_id);
        const c = appStore.agent.session.container;
        if (!(c instanceof ManagedRepositorySessionStore)) return all;
        const ws = this.currentWorkspace;
        return all.filter(s => s.workspace === ws);
    }

    get allTabs(): Array<{ id: string; session: AgentSessionStore | null }> {
        const sessionIds = new Set(this.agentSessions.map(s => s.id));
        const initializing = this.initializingTabIds
            .filter(id => !sessionIds.has(id))
            .map(id => ({ id, session: null as AgentSessionStore | null }));
        const sessions = this.agentSessions.map(s => ({ id: s.id, session: s }));
        return [...sortByOrder(sessions, appStore.project.selectedProject?.agent_session_order), ...initializing];
    }

    get canOrderSessions(): boolean {
        return !!appStore.project.selectedProject?.agent_session_order;
    }

    reorderSessionTabs(from: number, to: number) {
        const saved = appStore.project.selectedProject?.agent_session_order ?? [];
        appStore.project.setAgentSessionOrder(movedOrder(saved, this.allTabs.map(t => t.id), from, to));
    }

    reorderMemberTabs(from: number, to: number) {
        this._saveOpenMembers(movedOrder(this._openMemberIds, this.memberTabs.map(m => m.member_id), from, to));
    }

    // "Set up team": the setup wizard; the project dialog where the wizard cannot run.
    setUpTeam() {
        const id = appStore.project.selectedProjectId;
        if (id && this.teamAvailable && appStore.agent.session.teams && appStore.agent.session.project?.team) {
            this.closeTeamListOnPhone();
            appStore.state.openSetupWizard(id);
        } else {
            this.setTeamDialogOpen(true);
        }
    }

    takeMessageFocus() {
        this.messageFocus = null;
    }

    // The member to write the first task to, while the team has neither a task nor a message since its start.
    awaitsFirstTask(memberId: string): boolean {
        const team = this.team;
        return !!team && team.contact === memberId && team.messages.every(isStartRow) && !team.tasks.length;
    }

    selectDefaultTab() {
        // The default may be shown first while the remembered tab is still loading: it can replace it.
        const remembered = this._restorePending ? this._rememberedTabId : null;
        if (this.activeTabId && !(remembered && remembered !== this.activeTabId)) return;
        const tabs = this.allTabs;
        const id = remembered
            ?? (tabs.length > 0 ? tabs[tabs.length - 1].id
                : this.memberTabs.length > 0 ? MEMBER_TAB_PREFIX + this.memberTabs[0].member_id : null);
        if (!id) return;
        this._settingDefault = !remembered;
        this.activeTabId = id;
        this._settingDefault = false;
        if (remembered) this._restorePending = false;
    }

    selectClaudeSession(id: string) {
        this._leaveActiveTab(id, () => {
            this.activeTabId = id;
            this.pendingPromptText = null;
        });
    }

    // ── Team (PoC) ──────────────────────────────────────────────────────────────────

    // Teams exist only in cloned (managed) projects.
    get teamAvailable(): boolean {
        return appStore.agent.session.container instanceof ManagedRepositorySessionStore;
    }

    get team(): ProjectTeamStore | null {
        return appStore.agent.session.project?.team ?? null;
    }

    get teamMembers(): ProjectMemberStore[] {
        return this.hasTeam ? (this.team?.members ?? []) : [];
    }

    get teamListOpen(): boolean {
        return appStore.account.settings?.ui_team_list_open ?? true;
    }

    // Width (px) of the team list beside the chat (split sash) or over it (overlay handle).
    get teamListWidth(): number {
        return this._draggedTeamListWidth ?? appStore.account.settings?.ui_team_list_width ?? TEAM_LIST_DEFAULT_PX;
    }

    get hasTeam(): boolean {
        return !!this.team?.team_id;
    }

    // Messages to a member held back by a reached daily token budget.
    pausedCount(memberId: string): number {
        return this.team?.messages.filter(m => m.recipient === memberId && m.state === "paused").length ?? 0;
    }

    get totalUnread(): number {
        return this.teamMembers.reduce((n, m) => n + (m.unread || 0), 0);
    }

    get memberTabs(): ProjectMemberStore[] {
        const ids = this._openMemberIds;
        const byId = new Map(this.teamMembers.map(m => [m.member_id, m]));
        return ids.map(id => byId.get(id)).filter((m): m is ProjectMemberStore => !!m);
    }

    memberSession(member: ProjectMemberStore | null): AgentSessionStore | null {
        if (!member?.session_id) return null;
        return (appStore.agent.session.project?.agent_sessions ?? []).find(s => s.id === member.session_id) ?? null;
    }

    // The member's doer sessions, one per queue item: the open ones (running first) and the latest finished
    // (team setting doer_sessions_listed, 5 by default).
    memberDoerItems(memberId: string): QueueItemData[] {
        const mine = (this.team?.queue ?? []).filter(i => i.member === memberId);
        const open = mine.filter(i => i.state === "running" || i.state === "queued" || i.state === "held");
        const rank = (i: QueueItemData) => (i.state === "running" ? 0 : i.state === "held" ? 2 : 1);
        // A done item that shares its session (chat) with an open item of the same task is reachable through that one: hide it.
        const shared = (i: QueueItemData) => !!i.session_id && open.some(o => o.task === i.task && o.session_id === i.session_id);
        const finished = mine.filter(i => !open.includes(i) && !shared(i)).sort((a, b) => b.finished_at.localeCompare(a.finished_at)).slice(0, this.team?.members.find(m => m.member_id === memberId)?.doer_sessions_listed ?? 5);
        return [...open.slice().sort((a, b) => rank(a) - rank(b)), ...finished];
    }

    // The item shown in the Doer view: the pick if still listed, else the running one, else the first.
    memberDoerItem(memberId: string): QueueItemData | null {
        const items = this.memberDoerItems(memberId);
        return items.find(i => i.id === this.doerPicks[memberId]) ?? items[0] ?? null;
    }

    memberView(memberId: string): MemberViewKind {
        return this.memberViews[memberId] ?? "chat";
    }

    memberDraft(memberId: string): string {
        return this.memberDrafts[memberId] ?? "";
    }

    get activeMemberId(): string | null {
        return this.activeTabId?.startsWith(MEMBER_TAB_PREFIX) ? this.activeTabId.slice(MEMBER_TAB_PREFIX.length) : null;
    }

    get activeMember(): ProjectMemberStore | null {
        const id = this.activeMemberId;
        return id ? this.teamMembers.find(m => m.member_id === id) ?? null : null;
    }

    get activeSessionIdForPresence(): string | null {
        const member = this.activeMember;
        if (member) return member.session_id ?? null;
        return this.activeTabId?.startsWith(MEMBER_TAB_PREFIX) ? null : this.activeTabId;
    }

    // The agent sessions of the open tab, whose tools the row above the prompt shows: the session, or the
    // member's talker and doers, former ones included.
    get toolSessionIds(): string[] {
        const memberId = this.activeMemberId;
        if (!memberId) return this.activeTabId ? [this.activeTabId] : [];
        const sessions = appStore.agent.session.project?.agent_sessions ?? [];
        return sessions.filter(s => s.member_id === memberId).map(s => s.id);
    }

    get activeSession(): AgentSessionStore | null {
        const tabId = this.activeTabId;
        if (!tabId) return null;
        return this.agentSessions.find(s => s.id === tabId) ?? null;
    }

    get activeSessionBackend(): string | null {
        return this.tabSettings?.backend ?? null;
    }

    // The task of the member's running doer item (null when no doer item runs).
    runningDoerTask(memberId: string): string | null {
        return (this.team?.queue ?? []).find(i => i.member === memberId && i.state === "running")?.task ?? null;
    }

    // The member's running doer item (the first one), null when none runs.
    runningDoerItem(memberId: string): QueueItemData | null {
        return this.memberDoerItems(memberId).find(i => i.state === "running") ?? null;
    }

    // Activity of ALL the member's running doer items (sum of their sessions' thinking_dots), whichever item the Doer view shows.
    doerActivity(memberId: string): { thinking_dots: number } | null {
        const running = this.memberDoerItems(memberId).filter(i => i.state === "running");
        if (!running.length) return null;
        return { thinking_dots: running.reduce((n, i) => n + (this.doerSession(i)?.thinking_dots ?? 0), 0) };
    }

    doerSession(item: QueueItemData | null): AgentSessionStore | null {
        if (!item?.session_id) return null;
        return (appStore.agent.session.project?.agent_sessions ?? []).find(s => s.id === item.session_id) ?? null;
    }

    // Doer button click: show the running item (if any), else keep the last pick.
    openDoerView(memberId: string) {
        const running = this.runningDoerItem(memberId);
        if (running) this.setDoerPick(memberId, running.id);
        this.setMemberView(memberId, "doer");
    }

    // Queue item click in the members panel: open the member's tab in the Doer view on that item, then close the panel.
    openDoerItem(memberId: string, itemId: string) {
        this.setDoerPick(memberId, itemId);
        if (this.activeTabId === MEMBER_TAB_PREFIX + memberId) {
            this.setMemberView(memberId, "doer", () => this.closeTeamList());
        } else {
            this._tabOpenView = { memberId, view: "doer" };
            this.openMemberTab(memberId, true);
        }
    }

    // pickedInList: a click on the member in the panel closes it in both layouts, other openers only in the narrow one.
    openMemberTab(memberId: string, pickedInList = false) {
        this._leaveActiveTab(MEMBER_TAB_PREFIX + memberId, () => {
            const ids = this._openMemberIds;
            if (!ids.includes(memberId)) this._saveOpenMembers([...ids, memberId]);
            this.activeTabId = MEMBER_TAB_PREFIX + memberId;
            this.pendingPromptText = null;
            if (pickedInList) this.closeTeamList();
            else this.closeTeamListOnPhone();
        });
    }

    // ── Open File In ───────────────────────────────────────────────────────────────

    openFileInCode(relativePath: string) {
        appStore.state.requestOpenInCode(relativePath);
        appStore.state.requestSection("code");
    }

    openFileInReview(relativePath: string) {
        appStore.state.requestOpenInReview(relativePath);
        appStore.state.requestSection("review");
    }

    setDoerPick(memberId: string, itemId: string) {
        this.doerPicks = { ...this.doerPicks, [memberId]: itemId };
    }

    // From the divider beside the chat: width 0 closes the list, the saved width stays.
    dragTeamList(width: number) {
        if ((width > 0) !== this.teamListOpen) this.toggleTeamList();
        if (width > 0) this.setTeamListWidth(width);
        else this._draggedTeamListWidth = null;
    }

    // During a drag: local only. The account is saved once, on drag end (commitTeamListWidth).
    setTeamListWidth(width: number) {
        this._draggedTeamListWidth = Math.round(width);
    }

    // A hidden pane (width 0) keeps its last layout: switching layouts swaps the element tree and remounts every list.
    setLayoutWidth(width: number) {
        if (width > 0) this.layoutWidth = width;
    }

    // `shown` runs once the view is on screen (not when leaving unsaved edits is cancelled).
    setMemberView(memberId: string, view: MemberViewKind, shown?: () => void) {
        if (this.memberView(memberId) === view) {
            shown?.();
            return;
        }
        unsavedGuard.guardLeave(() => {
            this.memberViews = { ...this.memberViews, [memberId]: view };
            shown?.();
        });
    }

    // "Who gets the notice" of the budget tab: the stored receivers and the choices. "" = none stored (or none of
    // them is a member any more): then the default gets it, same rule as the agent's ProjectTeam._budget_notify.
    budgetNotice(notify: string[]): { value: string; options: { value: string; title: string }[] } {
        const members = this.team?.members ?? [];
        const fallback = members.find(m => m.member_id === "lead") ?? members.find(m => m.on);
        const options = [
            {
                value: "",
                title: fallback
                    ? t("team_dialog_budget_notice_default").replace("{name}", fallback.name)
                    : t("team_dialog_budget_notice_only_you"),
            },
            ...members.map(m => ({ value: m.member_id, title: m.name })),
        ];
        const stored = notify.flatMap(id => members.filter(m => m.member_id === id));
        const value = stored.map(m => m.member_id).join(",");
        // Several receivers can only be set outside this dialog: shown as one more choice, so none is hidden.
        if (stored.length > 1) options.push({ value, title: stored.map(m => m.name).join(", ") });
        return { value, options };
    }

    setTeamDialogOpen(open: boolean) {
        this.teamDialogOpen = open;
    }

    setUsageOpen(open: boolean) {
        this.usageOpen = open;
    }

    toggleTeamList() {
        appStore.account.saveSettings({ ui_team_list_open: !this.teamListOpen });
    }

    async toggleReadonlyMode() {
        if (!this.activeTabId || this.settingsLocked) return;
        const next = !this.tabSettings?.readonly_mode;
        await this.updateSessionSettings(this.activeTabId, { readonly_mode: next });
    }

    commitTeamListWidth() {
        const width = this._draggedTeamListWidth;
        if (width === null) return;
        if (width !== (appStore.account.settings?.ui_team_list_width ?? TEAM_LIST_DEFAULT_PX)) {
            appStore.account.saveSettings({ ui_team_list_width: width });
        }
        this._draggedTeamListWidth = null;
    }

    // The pane is too narrow for list + chat side by side: the list overlays the chat.
    get narrowLayout(): boolean {
        return this.layoutWidth > 0 && this.layoutWidth < NARROW_LAYOUT_PX;
    }

    // The overlay list's width: the stored width (shared with the split), kept within the overlay's limits.
    get overlayListWidth(): number {
        return clampOverlayWidth(this.teamListWidth, this.layoutWidth);
    }

    // Narrow layout: the overlay list closes (on a swipe, or when a member is opened from outside the list).
    closeTeamListOnPhone() {
        if (this.narrowLayout && this.teamListOpen) this.toggleTeamList();
    }

    // Closes the list in both layouts: a pick in it, or a pointer press in the agent pane outside it.
    closeTeamList() {
        if (this.teamListOpen) this.toggleTeamList();
    }

    // Closing a member tab only hides it: its conversation stays and comes back on reopen.
    closeMemberTab(memberId: string) {
        const close = () => {
            const ids = this._openMemberIds.filter(id => id !== memberId);
            this._saveOpenMembers(ids);
            if (this.activeTabId === MEMBER_TAB_PREFIX + memberId) {
                const raw = this.allTabs;
                // Only a shown tab: the saved ids also keep members who are no longer in the team.
                const shown = this.memberTabs.filter(m => m.member_id !== memberId);
                this.activeTabId = raw.length > 0 ? raw[raw.length - 1].id
                    : (shown.length > 0 ? MEMBER_TAB_PREFIX + shown[shown.length - 1].member_id : null);
            }
        };
        if (this.activeTabId === MEMBER_TAB_PREFIX + memberId) unsavedGuard.guardLeave(close);
        else close();
    }

    // "Close others" (keep = the clicked member, which is then shown) and "close all" (keep = null) of the
    // member tabs' menu. Regular chats stay: one may end when its tab closes.
    closeMemberTabs(keep: string | null) {
        let next = this.activeTabId;
        if (keep) next = MEMBER_TAB_PREFIX + keep;
        else if (this.activeMemberId) next = this.allTabs[this.allTabs.length - 1]?.id ?? null;
        this._leaveActiveTab(next, () => {
            this._saveOpenMembers(keep ? [keep] : []);
            if (next !== this.activeTabId) {
                this.pendingPromptText = null;
                this.activeTabId = next;
            }
        });
    }

    closeClaudeSession(id: string) {
        this.draftTabSettings.delete(id);
        this._dropAttachments(id);
        this.backendErrors.delete(id);
        this._pendingTabSettingsFlush.delete(id);
        if (this.activeTabId === id) {
            this.pendingPromptText = null;
            const remaining = this.allTabs.filter(t => t.id !== id);
            this.activeTabId = remaining.length > 0 ? remaining[remaining.length - 1].id : null;
        }

        const initIdx = this.initializingTabIds.indexOf(id);
        if (initIdx >= 0) {
            // createClaudeSession will see id missing and destroy the session on return
            this.initializingTabIds.splice(initIdx, 1);
            return;
        }

        appStore.agent.session.project?.destroy_agent_session(id);
    }

    changeMemberDraft(memberId: string, value: string) {
        this.memberDrafts = { ...this.memberDrafts, [memberId]: value };
    }

    changePrompt(value: string) {
        if (!this.activeTabId) return;
        this.ensureDraft(this.activeTabId).draft_prompt = value;
        this._pendingTabSettingsFlush.add(this.activeTabId);
    }

    async changeSessionBackend(id: string, backend: string) {
        this.backendErrors.delete(id);
        try {
            // Server drops model/effort on backend change; clear them locally too.
            // The server restarts the engine with the new backend.
            await this.updateSessionSettings(id, { backend, model: null, effort: null });
        } catch (e: any) {
            runInAction(() => { this.backendErrors.set(id, e?.message ?? String(e)); });
        }
    }

    changePosition(value: number | null, tabId?: string) {
        const id = tabId ?? this.activeTabId;
        if (!id) return;
        this.ensureDraft(id).position = value;
        this._pendingTabSettingsFlush.add(id);
    }

    // ── Session actions ───────────────────────────────────────────────────────────

    changeConfirmCloseId(id: string | null) {
        this.confirmCloseId = id;
    }

    // Text may be empty when files are attached. Upload errors show on the draft and keep it.
    async sendMemberMessage(memberId: string) {
        const team = this.team;
        if (!team || !this.canSendMember(memberId)) return;
        const text = this.memberDraft(memberId).trim();
        const files = this.attachments(MEMBER_TAB_PREFIX + memberId);
        let ids: string[];
        try { ids = await files.upload(); } catch { return; }  // shown on the draft
        this.changeMemberDraft(memberId, "");
        const sentRefs = [...this.contextRefs];
        const reply = this.questions.replyOf(team, memberId);
        this.questions.cancelReply(team, memberId);
        try {
            const contextRefs: ContextRefData[] = this.backendContextRefs;
            await team.send_message(memberId, text, ids.length > 0 ? ids : undefined,
                this.contextFilePaths.length > 0 ? this.contextFilePaths : null,
                contextRefs.length > 0 ? contextRefs : null,
                reply?.id, undefined, reply?.text);  // the question's text as it was when Reply was pressed
            files.clear();
            appStore.state.clearSentContext(sentRefs);
        } catch (e: any) {
            runInAction(() => {
                this.changeMemberDraft(memberId, text);
                if (reply) this.questions.reply(team, memberId, reply);
            });
            throw e;
        }
    }

    async sendPrompt() {
        const text = this.prompt.trim();
        const session = this.activeSession;
        // One send at a time: a second trigger while this one runs (e.g. a touch keyboard's
        // follow-up click) would read the box mid-send and queue that text as a second message.
        if (!this.canSendPrompt || !this.isConnected || !session || this._sending) return;
        this._sending = true;
        try {
            await this._sendPrompt(text, session);
        } finally {
            this._sending = false;
        }
    }

    // Backend, model and readonly apply per turn; changing them mid-turn would not affect it.
    // Backend of the active tab when loading its models failed for lack of a login. Only the engine's
    // own error carries that flag; an RPC error from switching backends doesn't.
    get loginBackend(): string | null {
        const id = this.activeTabId;
        if (!id || this.backendErrors.get(id) || !this.activeSession?.options_auth_required) return null;
        return this.tabSettingsFor(id).backend ?? null;
    }

    get settingsLocked(): boolean {
        return this.isStreaming || this.isTabInitializing;
    }

    // Returns resolved (non-null) settings by merging draft overrides → server
    // tab_settings. Type is inferred from the returned object.
    tabSettingsFor(id: string) {
        const session = this.agentSessions.find(s => s.id === id);
        const ts = session?.tab_settings;
        const draft = this.ensureDraft(id);
        // Only installed agents count as selected; the server's create-time default doesn't.
        const stored = draft.backend ?? ts?.backend ?? null;
        const backend: string | null = stored && appStore.agent.session?.harnesses?.installed[stored] ? stored : null;
        return {
            // Getters: reading the other fields (the backend, in a list's render) must not make the reader depend on the
            // prompt, which changes with every typed letter, or on the scroll position, which changes with every row the
            // user scrolls past.
            get draft_prompt(): string { return draft.draft_prompt ?? ts?.draft_prompt ?? ""; },
            get position(): number | null { return draft.position !== undefined ? draft.position : (ts?.position ?? null); },  // null = bottom
            model: draft.model ?? ts?.model ?? "",  // "" = the agent's own default
            effort: draft.effort ?? ts?.effort ?? "",
            backend,
            readonly_mode: draft.readonly_mode ?? ts?.readonly_mode ?? false,
        };
    }

    get tabSettings() {
        if (!this.activeTabId) return null;
        return this.tabSettingsFor(this.activeTabId);
    }

    // ── Prompt ────────────────────────────────────────────────────────────────────

    get prompt(): string {
        return this.tabSettings?.draft_prompt ?? "";
    }

    get promptParts() {
        return this.draftParts(this.activeTabId ?? "", this.prompt);
    }

    changePromptText(text: string) {
        this.changePrompt(joinDraft(this.promptParts.quotes, text));
    }

    // The selection goes into the bar over the prompt; the cursor goes after the typed text.
    quoteSelection(selected: string) {
        const quote = trimQuote(selected);
        if (!this.activeTabId || !quote) return;
        const { quotes, text } = this.promptParts;
        this.changePrompt(this.quotedDraft(this.activeTabId, [...quotes, quote], text));
        this.promptCursorRequest = { pos: text.length };
    }

    removePromptQuote(index: number) {
        if (!this.activeTabId) return;
        const { quotes, text } = this.promptParts;
        this.changePrompt(this.quotedDraft(this.activeTabId, quotes.filter((_, i) => i !== index), text));
    }

    draftParts(key: string, draft: string) {
        return splitDraft(draft, this.draftQuotes[key] ?? []);
    }

    // Sets the quotes of an input and returns its draft with them.
    quotedDraft(key: string, quotes: string[], text: string): string {
        this.draftQuotes = { ...this.draftQuotes, [key]: quotes };
        return joinDraft(quotes, text);
    }

    // ── Session settings ──────────────────────────────────────────────────────────

    async updateSessionSettings(id: string, patch: Partial<Pick<TabSettingsData, "model" | "effort" | "backend" | "readonly_mode">>) {
        const session = this.agentSessions.find(s => s.id === id);
        if (!session) return;
        const current = this.tabSettingsFor(id);
        const draft = this.ensureDraft(id);
        // Optimistic update so the UI reflects the change immediately.
        runInAction(() => {
            if (patch.model !== undefined) draft.model = patch.model;
            if (patch.effort !== undefined) draft.effort = patch.effort;
            if (patch.backend !== undefined) draft.backend = patch.backend;
            if (patch.readonly_mode !== undefined) draft.readonly_mode = patch.readonly_mode;
        });
        // `!== undefined`, not `??`: an explicit null means "Default" and must not fall back.
        const pick = <K extends keyof typeof patch>(k: K) => (patch[k] !== undefined ? patch[k] : current[k]);
        await session.update_settings(
            pick("model"),
            pick("effort"),
            pick("backend"),
            pick("readonly_mode"),
            session.tab_settings?.draft_prompt ?? null,
            session.tab_settings?.position ?? null,
        );
        // Server patch has arrived (protocol guarantee) — clear draft so server is authoritative.
        runInAction(() => {
            if (patch.model !== undefined) draft.model = null;
            if (patch.effort !== undefined) draft.effort = null;
            if (patch.backend !== undefined) draft.backend = null;
            if (patch.readonly_mode !== undefined) draft.readonly_mode = null;
        });
        if (patch.backend !== undefined || patch.model !== undefined || patch.effort !== undefined) {
            this._rememberLastUsed(id);
        }
    }

    get readonlyMode(): boolean {
        return this.tabSettings?.readonly_mode ?? false;
    }

    // ── Scroll ────────────────────────────────────────────────────────────────────
    // A session tab's saved place: the server has the row's index in the history (null = at the end), the list works
    // with row keys. These are called long after a render, so they look everything up when called.

    // The keys under which the sessions and members there are now keep their history.
    private get _historyOwners(): string[] {
        return [
            ...(appStore.agent.session.project?.agent_sessions ?? []).map(s => s.id),
            ...this.teamMembers.map(m => `${this._projectKey}:${m.member_id}`),
        ];
    }

    // Your messages with a member.
    chatHistoryFor(memberId: string): ChatHistory<TeamMessageData> {
        const project = this._projectKey, key = `${project}:${memberId}`;
        let history = this._histories.get(key) as ChatHistory<TeamMessageData> | undefined;
        if (!history) {
            const team = () => this._projectKey === project ? this.team : null;
            history = new ChatHistory<TeamMessageData>(
                () => {
                    const member = this.teamMembers.find(m => m.member_id === memberId), all = team()?.messages;
                    if (!member || !all) return undefined;
                    const byId = new Map(all.map(m => [m.id, m]));
                    const rows = (member.chat ?? []).map(id => byId.get(id)).filter((m): m is TeamMessageData => !!m);
                    return this.awaitsFirstTask(memberId) ? [...rows, FIRST_TASK_ROW] : rows;
                },
                {
                    older: (before, limit) => team()?.older_items(memberId, before, limit) ?? Promise.reject(new Error("team gone")),
                    newer: (after, limit) => team()?.newer_items(memberId, after, limit) ?? Promise.reject(new Error("team gone")),
                    find: text => team()?.find_text(memberId, text) ?? Promise.reject(new Error("team gone")),
                },
                m => m.id,
            );
            this._histories.set(key, history);
        }
        return history;
    }

    historyFor(tabId: string): ChatHistory<PromptEventStore> {
        let history = this._histories.get(tabId) as ChatHistory<PromptEventStore> | undefined;
        if (!history) {
            const session = () => appStore.agent.session.project?.agent_sessions?.find(s => s.id === tabId);
            history = new ChatHistory<PromptEventStore>(
                () => session()?.flat_history,
                {
                    older: (before, limit) => session()?.older_items(before, limit) ?? Promise.reject(new Error("session gone")),
                    newer: (after, limit) => session()?.newer_items(after, limit) ?? Promise.reject(new Error("session gone")),
                    find: text => session()?.find_text(text) ?? Promise.reject(new Error("session gone")),
                },
                item => item.event_id,
            );
            this._histories.set(tabId, history);
        }
        return history;
    }

    // The chat on screen: what the search of the pane is for.
    get shownHistory(): ChatHistory<any> | null {
        const id = this.activeMemberId;
        if (!id) return this.activeTabId ? this.historyFor(this.activeTabId) : null;
        const member = this.teamMembers.find(m => m.member_id === id);
        if (!member) return null;
        const view = this.memberView(id);
        if (view === "chat") return this.chatHistoryFor(id);
        if (view === "knowledge") return null;
        const session = view === "doer" ? this.doerSession(this.memberDoerItem(id)) : this.memberSession(member);
        return session ? this.historyFor(session.id) : null;
    }

    // Returns the keys of the older rows it held.
    dropHistory(tabId: string): string[] {
        const history = this._histories.get(tabId);
        if (!history) return [];
        history.dispose();
        this._histories.delete(tabId);
        return history.olderKeys();
    }

    dispose() {
        this.tools.dispose();
        Array.from(this._histories.keys()).forEach(id => this.dropHistory(id));
    }

    private _historyKeys(tabId: string): string[] {
        return this.allTabs.find(tab => tab.id === tabId)?.session?.flat_history.map(item => item?.event_id) ?? [];
    }

    readScrollPlace(tabId: string): ListMemo {
        const position = this.tabSettingsFor(tabId).position;
        let place = this.scrollPlaces.get(tabId);
        // No saved index: at the end, unless the place is on an older row, which has none.
        if (position === null && !(place && this._histories.get(tabId)?.isOlder(place.key))) return { stuck: true, anchor: null };
        if (!place) {  // after a reload: the saved row, from its start
            const keys = this._historyKeys(tabId);
            place = { key: keys[Math.min(position!, keys.length - 1)], inset: 0 };
            this.scrollPlaces.set(tabId, place);
        }
        return { stuck: false, anchor: place };
    }

    writeScrollPlace(tabId: string, memo: ListMemo) {
        if (memo.stuck) {
            this.scrollPlaces.delete(tabId);
            if (this.tabSettingsFor(tabId).position !== null) this.changePosition(null, tabId);
        } else if (memo.anchor) {
            this.scrollPlaces.set(tabId, memo.anchor);
            this.followScrollPlace(tabId);
        }
    }

    // The saved index of a scrolled-up tab is that of its row in the live history now. An older row has none (a reload
    // then shows the end); a row that is gone: the oldest.
    followScrollPlace(tabId: string) {
        const place = this.scrollPlaces.get(tabId), keys = this._historyKeys(tabId);
        if (!place || !keys.length) return;
        const found = keys.indexOf(place.key);
        const index = found < 0 && this._histories.get(tabId)?.isOlder(place.key) ? null : Math.max(0, found);
        if (index !== this.tabSettingsFor(tabId).position) this.changePosition(index, tabId);
    }

    createClaudeSession() {
        if (!this.canCreateSession) return;
        unsavedGuard.guardLeave(() => { this._createClaudeSession(); });
    }

    // Stop: the agent hands back the messages that were still waiting; they go before whatever is
    // typed in the composer now (nothing typed there is lost), their files into the draft.
    async interruptClaudeSession() {
        const session = this.activeSession;
        const tabId = this.activeTabId;
        if (!session || !tabId) return;
        const back = await session.interrupt() as { text?: string; attachments?: AttachmentData[] } | null;
        if (!back) return;
        const text = back.text ?? "";
        runInAction(() => {
            const draft = this.ensureDraft(tabId);
            if (text) {
                const cur = this.prompt;
                const { quotes, text: typed } = this.draftParts(tabId, cur);  // quotes stay over the input
                draft.draft_prompt = joinDraft(quotes, typed ? text + "\n" + typed : text);
                this._pendingTabSettingsFlush.add(tabId);
            }
            if (back.attachments?.length) this.attachments(tabId).restore(back.attachments);
        });
    }

    private _dropAttachments(tabId: string) {
        this._attachmentDrafts.get(tabId)?.clear();
        this._attachmentDrafts.delete(tabId);
    }

    // The project's remembered tab, if it still exists.
    private get _rememberedTabId(): string | null {
        const id = appStore.project.selectedProject?.agent_last_tab;
        if (!id) return null;
        if (id.startsWith(MEMBER_TAB_PREFIX)) {
            return this.memberTabs.some(m => MEMBER_TAB_PREFIX + m.member_id === id) ? id : null;
        }
        return this.allTabs.some(t => t.id === id) ? id : null;
    }

    private get _projectKey(): string {
        const p = appStore.agent.session.project;
        return p?.managed_repo_url ?? p?.path ?? "";
    }

    // Open member tabs and the last opened tab are kept in the project entity (backend), per account.
    private get _openMemberIds(): string[] {
        return appStore.project.selectedProject?.agent_member_tabs ?? [];
    }

    private _saveOpenMembers(ids: string[]) {
        appStore.project.setAgentMemberTabs(ids);
    }

    // Leaving the active tab (or a member's view) drops its unsaved forms (Knowledge, Reminders): ask first.
    private _leaveActiveTab(nextTabId: string | null, leave: () => void) {
        if (nextTabId === this.activeTabId) leave();
        else unsavedGuard.guardLeave(leave);
    }

    // ── Tab settings (merged server + draft) ─────────────────────────────────────

    private ensureDraft(id: string): DraftTabSettings {
        if (!this.draftTabSettings.has(id)) {
            const ts = this.agentSessions.find(s => s.id === id)?.tab_settings;
            this.draftTabSettings.set(id, {
                draft_prompt: ts?.draft_prompt ?? null,
                position: undefined,
                model: null,
                effort: null,
                backend: null,
                readonly_mode: null,
            });
        }
        return this.draftTabSettings.get(id)!;
    }

    private async _sendPrompt(text: string, session: AgentSessionStore) {
        const tabId = this.activeTabId!;
        const files = this.attachments(tabId);
        // Upload first: on failure the text and files stay in the box.
        let ids: string[];
        try { ids = await files.upload(); } catch { return; }  // shown on the draft
        // "" rather than null: null falls back to the draft last saved on the server (an older
        // prefix of the text) until the flush in `try` lands.
        this.ensureDraft(tabId).draft_prompt = "";
        this._pendingTabSettingsFlush.add(tabId);

        // TODO: improve observable rpc to allow pass observables bybref
        const sentRefs = [...this.contextRefs];
        const contextRefs: ContextRefData[] = this.backendContextRefs;
        try {
            await this._flushDraft(tabId);
            files.clear();
            runInAction(() => {
                this.pendingPromptText = text;
            });
            await session.run_prompt(
                text,
                this.contextFilePaths.length > 0 ? this.contextFilePaths : null,
                contextRefs.length > 0 ? contextRefs : null,
                null,
                ids.length > 0 ? ids : undefined,
            );
        } catch (e: any) {
            // Not sent: the text goes back into the box, before whatever was typed meanwhile.
            runInAction(() => {
                const draft = this.ensureDraft(tabId);
                draft.draft_prompt = draft.draft_prompt ? text + "\n" + draft.draft_prompt : text;
                this._pendingTabSettingsFlush.add(tabId);
                this.pendingPromptText = null;
            });
            throw e;
        }

        runInAction(() => {
            appStore.state.clearSentContext(sentRefs);
            this.pendingPromptText = null;
        });
    }

    // Remembered account-wide so the next new tab starts on the same agent setup.
    private _rememberLastUsed(id: string) {
        const ts = this.agentSessions.find(s => s.id === id)?.tab_settings;
        if (!ts?.backend) return;
        appStore.account.saveSettings({
            agent_last_backend: ts.backend,
            agent_last_model: ts.model ?? "",
            agent_last_effort: ts.effort ?? "",
        });
    }

    private async _flushTabSettingsLoop() {
        while (true) {
            await new Promise<void>(resolve => setTimeout(resolve, 2000));
            for (const session of this.agentSessions) {
                if (this._pendingTabSettingsFlush.has(session.id)) {
                    await this._flushDraft(session.id);
                }
            }
        }
    }

    private async _flushDraft(id: string) {
        const session = this.agentSessions.find(s => s.id === id);
        if (!session) return;
        const ts = session.tab_settings;
        const draft = this.draftTabSettings.get(id);
        this._pendingTabSettingsFlush.delete(id);
        // An undefined draft position was not set here: the saved one stays (null would save "at the bottom" over it).
        const position = draft?.position !== undefined ? draft.position : (ts?.position ?? null);
        await session.update_settings(
            ts?.model ?? null,
            ts?.effort ?? null,
            ts?.backend ?? null,
            ts?.readonly_mode ?? null,
            draft?.draft_prompt ?? null,
            position,
        );
    }

    private async _createClaudeSession() {
        const project = appStore.agent.session.project;
        if (!project) return;

        const id = uuidv4();

        runInAction(() => {
            this.initializingTabIds.push(id);
            this.draftTabSettings.set(id, { draft_prompt: null, position: null, model: null, effort: null, backend: null, readonly_mode: null });
            this.activeTabId = id;
            this.sessionCreatedCount++;
            this.pendingPromptText = null;
        });

        const acct = appStore.account.settings;
        const installed = appStore.agent.session?.harnesses?.installed ?? {};
        // Last-used agent if still installed; otherwise none, so the tab shows the agent picker.
        const last = acct?.agent_last_backend && installed[acct.agent_last_backend] ? acct.agent_last_backend : undefined;
        const result = await project.create_agent_session(last, id);

        let sessionReady = false;
        runInAction(() => {
            const idx = this.initializingTabIds.indexOf(id);
            if (idx < 0) {
                // Tab was closed while RPC was in flight — destroy the created session
                if (result) appStore.agent.session.project?.destroy_agent_session(id);
                return;
            }
            this.initializingTabIds.splice(idx, 1);
            if (!result) {
                this.draftTabSettings.delete(id);
                if (this.activeTabId === id) this.activeTabId = null;
            } else {
                sessionReady = true;
            }
        });

        const backend = this.tabSettingsFor(id).backend;
        if (!sessionReady || !backend) return;
        if (last && backend === last) {
            // Model/effort ids are backend-specific, so they're only reused with their backend.
            await this.updateSessionSettings(id, { model: acct!.agent_last_model || null, effort: acct!.agent_last_effort || null });
        }
    }

}
