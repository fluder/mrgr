import { makeAutoObservable } from "mobx";
import { createShare, replayMark } from "@/recorder/recorder";

export type LinkState = "idle" | "loading" | "ready" | "failed";

// A cut around a mark covers this much before and after it.
const MARK_CUT_FROM = "-5s";
const MARK_CUT_TO = "+5s";

/** State of the replay debug dialogs (debug dialog, mark-name dialog); the recorder owns the recording itself. */
class ReplayDebugStore {
    debugOpen = false;
    markDialogOpen = false;
    markName = "";
    link: string | null = null;
    linkState: LinkState = "idle";
    cutName = "";
    cutLink: string | null = null;
    cutState: LinkState = "idle";
    // How many times each name was marked in this tab: a repeated name needs its nth picked in the cut.
    private markCounts = new Map<string, number>();

    constructor() {
        makeAutoObservable(this);
    }

    setMarkName(value: string) { this.markName = value; }

    openDebug() {
        this.debugOpen = true;
        this.markName = "";
        this.cutLink = null;
        this.cutState = "idle";
        this.loadLink();
    }

    closeDebug() { this.debugOpen = false; }
    openMarkDialog() { this.markName = ""; this.markDialogOpen = true; }
    closeMarkDialog() { this.markDialogOpen = false; }

    async loadLink() {
        if (this.linkState === "loading") return;
        this.linkState = "loading";
        const url = await createShare("Debug");
        this.link = url;
        this.linkState = url ? "ready" : "failed";
    }

    /** The hotkey dialog: names the moment, nothing else. */
    saveMarkFromDialog() {
        const name = this.markName.trim();
        if (!name) return;
        this.count(name);
        replayMark(name);
        this.markDialogOpen = false;
    }

    /** The debug dialog: names the moment, then makes a link to the cut around it. */
    async addMarkWithCut() {
        const name = this.markName.trim();
        if (!name || this.cutState === "loading") return;
        const nth = this.count(name);
        replayMark(name);
        this.cutName = name;
        this.markName = "";
        await this.loadCut(name, nth);
    }

    async retryCut() {
        if (!this.cutName || this.cutState === "loading") return;
        await this.loadCut(this.cutName, this.markCounts.get(this.cutName) ?? 1);
    }

    private async loadCut(name: string, nth: number) {
        this.cutState = "loading";
        this.cutLink = null;
        const url = await createShare(name, { mark: name, nth, from: MARK_CUT_FROM, to: MARK_CUT_TO });
        this.cutLink = url;
        this.cutState = url ? "ready" : "failed";
    }

    private count(name: string): number {
        const n = (this.markCounts.get(name) ?? 0) + 1;
        this.markCounts.set(name, n);
        return n;
    }
}

export const replayDebugStore = new ReplayDebugStore();
