import { runInAction } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";

// State of the Sandbox tab. Which engine can run here, and why not, comes from the agent.
export class JailSettingsUiStore {
    picked: string | null = null;           // chosen in the list, not applied yet ("" = container default)
    busy: boolean = false;                  // applying
    checking: boolean = false;
    applyError: string | null = null;

    constructor() {
        initComponentStore(this);
    }

    get jail() {
        return appStore.agent.session?.jail ?? null;
    }

    get chosen(): string {
        return this.picked ?? this.jail?.engine ?? "";
    }

    // Why a choice can't run here ("" = it can). "auto" needs one of nsjail and fence.
    reason(id: string): string {
        const engines = this.jail?.engines ?? {};
        if (id === "auto") {
            const candidates = ["nsjail", "fence"].map(name => engines[name]).filter(Boolean);
            if (!candidates.length || candidates.some(e => e.available)) return "";
            return candidates.map(e => `${e.id}: ${e.reason}`).join("\n");
        }
        const info = engines[id || this.jail?.default_engine || ""];
        if (id === "" && this.jail?.default_engine === "auto") return this.reason("auto");
        return info && !info.available ? info.reason : "";
    }

    get canApply(): boolean {
        return !!this.jail && !this.busy && this.chosen !== this.jail.engine && !this.reason(this.chosen);
    }

    pick(id: string) {
        this.picked = id;
        this.applyError = null;
    }

    async recheck() {
        if (this.checking) return;
        this.checking = true;
        this.applyError = null;
        try {
            await this.jail?.refresh();
        } catch {
            // Not reachable: the values shown stay.
        } finally {
            runInAction(() => { this.checking = false; });
        }
    }

    async apply() {
        if (!this.canApply) return;
        this.busy = true;
        this.applyError = null;
        try {
            await this.jail!.set_engine(this.chosen);
            runInAction(() => { this.picked = null; });
        } catch (e: any) {
            runInAction(() => { this.applyError = e?.message ?? String(e); });
        } finally {
            runInAction(() => { this.busy = false; });
        }
    }
}
