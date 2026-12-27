import { makeAutoObservable, reaction } from "mobx";
import { appStore } from "@/app_store";
import type { BrowserSessionStore } from "@/app_store/agent/BrowserSession.generated";

const MAX_LIVE = 5;
const MOBILE_QUERY = "(max-width: 768px)";  // as in App's store

// What the row needs from the pane: the open tab, and the agent sessions whose tools that tab shows.
export interface AgentToolsHost {
    activeTabId: string | null;
    toolSessionIds: string[];
}

// The row of the agent's live tools above the prompt (browsers).
export class AgentToolsStore {
    isMobile: boolean = window.matchMedia(MOBILE_QUERY).matches;
    // Used only with a backend that doesn't store the fold with the project.
    private foldedHere = false;
    held = false;   // the last tool left: its space stays, so the chat doesn't jump
    slide = false;  // the first tool appeared on the open tab: the row slides in
    pageVisible = document.visibilityState === "visible";
    // Cards whose picture is on screen (unfolded, in view, pane open).
    seen = new Set<string>();
    // The last picture of each browser (data URL), shown until its video plays again.
    readonly pictures = new Map<string, string>();
    private onVisibility = () => this.setPageVisible(document.visibilityState === "visible");
    private mq = window.matchMedia(MOBILE_QUERY);
    private onMedia = (e: MediaQueryListEvent) => this.setMobile(e.matches);
    private stopWatching: () => void;

    constructor(private host: AgentToolsHost) {
        makeAutoObservable<this, "host" | "mq" | "onMedia" | "onVisibility" | "stopWatching">(this, { host: false, mq: false, onMedia: false, onVisibility: false, pictures: false, stopWatching: false }, { autoBind: true });
        this.mq.addEventListener("change", this.onMedia);
        document.addEventListener("visibilitychange", this.onVisibility);
        let last: { tab: string | null; any: boolean } | null = null;
        this.stopWatching = reaction(
            () => ({ tab: this.host.activeTabId, any: this.browsers.length > 0 }),
            (now) => {
                this.changed(last?.tab === now.tab ? last.any : null, now.any);
                last = now;
            },
            { fireImmediately: true, equals: (a, b) => a.tab === b.tab && a.any === b.any },
        );
    }

    // In opening order (the backend adds each new session at the end). The user's own have no owner.
    get browsers(): BrowserSessionStore[] {
        const owners = new Set(this.host.toolSessionIds);
        return Object.values(appStore.agent.session.project?.deployment?.browser_sessions ?? {})
            .filter(b => b.is_alive && !!b.owner_session_id && owners.has(b.owner_session_id));
    }

    // The first few seen cards, in row order; the others stay icon and name.
    get liveIds(): Set<string> {
        return new Set(this.browsers.filter(b => this.seen.has(b.id)).slice(0, MAX_LIVE).map(b => b.id));
    }

    // Seen, but over the limit.
    overLimit(id: string): boolean {
        return this.seen.has(id) && !this.liveIds.has(id);
    }

    // Whether this card asks for video now.
    isLive(id: string): boolean {
        return this.pageVisible && this.liveIds.has(id);
    }

    setSeen(id: string, seen: boolean) {
        if (seen) this.seen.add(id);
        else this.seen.delete(id);
    }

    private setPageVisible(visible: boolean) {
        this.pageVisible = visible;
    }

    // The project's value for this kind of device; undefined = the backend has none.
    private get savedFolded(): boolean | undefined {
        const project = appStore.project.selectedEntity?.value;
        return this.isMobile ? project?.agent_tools_folded_mobile : project?.agent_tools_folded;
    }

    get folded(): boolean {
        return this.savedFolded ?? this.foldedHere;
    }

    toggleFolded() {
        if (this.savedFolded === undefined) this.foldedHere = !this.foldedHere;
        else appStore.project.setAgentToolsFolded(!this.savedFolded, this.isMobile);
        this.slide = false;
    }

    // `had`: whether the same tab showed tools before; null after a tab change.
    private changed(had: boolean | null, has: boolean) {
        this.slide = had === false && has && !this.held;  // the empty space is still there
        this.held = had === true && !has;
    }

    // A message was sent: the empty space goes.
    release() {
        this.held = false;
    }

    private setMobile(mobile: boolean) {
        this.isMobile = mobile;
    }

    dispose() {
        this.mq.removeEventListener("change", this.onMedia);
        document.removeEventListener("visibilitychange", this.onVisibility);
        this.stopWatching();
    }
}
