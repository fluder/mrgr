import { autorun, makeAutoObservable, observable, reaction } from "mobx";
import { appStore } from "@/app_store";
import type { BrowserSessionStore } from "@/app_store/agent/BrowserSession.generated";
import type { DeploymentProcessStore } from "@/app_store/agent/DeploymentProcess.generated";
import type { TerminalSessionStore } from "@/app_store/agent/TerminalSession.generated";
import { CARD_LINES, logLine, watchTerminal } from "./cardLines";

const MAX_LIVE = 5;
const MOBILE_QUERY = "(max-width: 768px)";  // as in App's store
const STILL_QUERY = "(prefers-reduced-motion: reduce)";

// What the row needs from the pane: the open tab, and the agent sessions whose tools that tab shows.
export type ToolCardItem =
    | { kind: "process"; id: string; source: DeploymentProcessStore }
    | { kind: "browser"; id: string; source: BrowserSessionStore }
    | { kind: "terminal"; id: string; source: TerminalSessionStore };

export interface AgentToolsHost {
    activeTabId: string | null;
    toolSessionIds: string[];
}

// The row of the agent's live tools above the prompt (browsers, deploys and their logs, terminals).
export class AgentToolsStore {
    isMobile: boolean = window.matchMedia(MOBILE_QUERY).matches;
    // Used only with a backend that doesn't store the fold with the project.
    private foldedHere = false;
    // Cards that appeared or left on the open tab and are still animating; the style sheet tells when they are done.
    readonly coming = new Set<string>();
    readonly leaving = observable.map<string, ToolCardItem>({}, { deep: false });
    pageVisible = document.visibilityState === "visible";
    // Cards whose picture or lines are on screen (unfolded, in view, pane open).
    seen = new Set<string>();
    // The last picture of each browser (data URL), shown until its video plays again.
    readonly pictures = new Map<string, string>();
    // The last lines of the text cards, as HTML.
    readonly lines = observable.map<string, string[]>({}, { deep: false });
    // Card ids in the order they appeared here: decides between cards the agent gives no time for.
    order: string[] = [];
    private onVisibility = () => this.setPageVisible(document.visibilityState === "visible");
    private mq = window.matchMedia(MOBILE_QUERY);
    private onMedia = (e: MediaQueryListEvent) => this.setMobile(e.matches);
    private stopWatching: () => void;

    constructor(private host: AgentToolsHost) {
        makeAutoObservable<this, "host" | "mq" | "onMedia" | "onVisibility" | "stopWatching">(this, { host: false, mq: false, onMedia: false, onVisibility: false, pictures: false, lines: false, leaving: false, stopWatching: false }, { autoBind: true });
        this.mq.addEventListener("change", this.onMedia);
        document.addEventListener("visibilitychange", this.onVisibility);
        let last: { tab: string | null; items: ToolCardItem[] } | null = null;
        this.stopWatching = reaction(
            () => ({ tab: this.host.activeTabId, items: this.found }),
            (now) => {
                this.keepOrder(now.items.map(c => c.id));
                if (last?.tab === now.tab) this.changed(last.items, now.items);
                else this.settle();
                last = now;
            },
            { fireImmediately: true, equals: (a, b) => a.tab === b.tab && a.items.map(c => c.id).join() === b.items.map(c => c.id).join() },
        );
    }

    // In opening order (the backend adds each new session at the end). The user's own have no owner.
    get browsers(): BrowserSessionStore[] {
        const owners = new Set(this.host.toolSessionIds);
        return Object.values(appStore.agent.session.project?.deployment?.browser_sessions ?? {})
            .filter(b => b.is_alive && !!b.owner_session_id && owners.has(b.owner_session_id));
    }

    // The agents' deploys, log reads and terminals whose card the agent still shows. An agent without these
    // fields sets no owner.
    private get found(): ToolCardItem[] {
        const owners = new Set(this.host.toolSessionIds);
        const shown = (x: { owner_session_id: string | null; card_visible: boolean }) =>
            x.card_visible && !!x.owner_session_id && owners.has(x.owner_session_id);
        const deployment = appStore.agent.session.project?.deployment;
        const terminals = { ...deployment?.closed_terminal_sessions, ...deployment?.terminal_sessions };
        return [
            ...Object.values(deployment?.processes.processes ?? {}).filter(shown)
                .map(source => ({ kind: "process" as const, id: source.id, source })),
            ...this.browsers.map(source => ({ kind: "browser" as const, id: source.id, source })),
            ...Object.values(terminals).filter(shown)
                .map(source => ({ kind: "terminal" as const, id: source.id, source })),
        ];
    }

    // Oldest card first, by the agent's time, so that a reload keeps the order. An agent without it: as they
    // appeared here.
    get cards(): ToolCardItem[] {
        const shownAt = (c: ToolCardItem) => c.source.card_shown_at ?? Number.MAX_VALUE;
        const at = (id: string) => {
            const i = this.order.indexOf(id);
            return i < 0 ? this.order.length : i;
        };
        return [...this.found, ...this.leaving.values()].sort((a, b) => shownAt(a) - shownAt(b) || at(a.id) - at(b.id));
    }

    // How the whole row moves: it opens for its first cards and closes after its last.
    get rowMotion(): "opening" | "closing" | null {
        const cards = this.cards;
        if (cards.length === 0) return null;
        if (cards.every(c => this.coming.has(c.id))) return "opening";
        return cards.every(c => this.leaving.has(c.id)) ? "closing" : null;
    }

    private keepOrder(ids: string[]) {
        const known = new Set(this.order);
        const added = ids.filter(id => !known.has(id));
        if (added.length > 0) this.order = [...this.order, ...added];
    }

    // Keeps the lines of a text card up to date until the returned stop is called.
    watchLines(card: Exclude<ToolCardItem, { kind: "browser" }>): () => void {
        const set = (lines: string[]) => { this.setLines(card.id, lines); };
        if (card.kind === "terminal") return watchTerminal(card.source, set);
        return autorun(() => set(card.source.output_lines.slice(-CARD_LINES).map(logLine)));
    }

    private setLines(id: string, lines: string[]) {
        this.lines.set(id, lines);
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
        this.settle();
    }

    // Cards came or went on the open tab. Nothing is animated where nothing is seen, or where the system asks
    // for no motion.
    private changed(before: ToolCardItem[], now: ToolCardItem[]) {
        if (!this.pageVisible || window.matchMedia(STILL_QUERY).matches) {
            this.settle();
            return;
        }
        const had = new Set(before.map(c => c.id));
        const has = new Set(now.map(c => c.id));
        for (const card of now) {
            if (!had.has(card.id)) this.coming.add(card.id);
            this.leaving.delete(card.id);
        }
        for (const card of before) {
            if (has.has(card.id)) continue;
            this.coming.delete(card.id);
            this.leaving.set(card.id, card);
        }
    }

    // The animation of one card has ended; without an id, all of them.
    settle(id?: string) {
        if (id === undefined) {
            this.coming.clear();
            this.leaving.clear();
        } else {
            this.coming.delete(id);
            this.leaving.delete(id);
        }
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
