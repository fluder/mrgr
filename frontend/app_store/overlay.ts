import { makeAutoObservable, reaction, runInAction } from "mobx";
import { ManagedRepositorySessionStore, ManagedRepositoryWorkspaceStore, type ManagedRepositoryChangeSetStore, type ManagedRepositoryCommitStore } from "@/app_store/agent";

/** The overlay shown instead of the branch: a whole delivery (changeId "") or one of its changes. */
export interface Overlay {
    sessionId: string;
    changeId: string;
}

export interface DeliveryInfo {
    sessionId: string;
    /** Short name: the team task id of the delivery, else the agent session name. */
    name: string;
    changes: ManagedRepositoryCommitStore[];
}

/** A file no handed-in delivery has any more; added: the delivery created it (the branch lacks it). */
export interface GoneFile {
    path: string;
    added: boolean;
}

const SHORT_CHANGE_ID = 8;

/** A delivery's handed-in changes in order (commits is keyed by change id). */
export function deliveryCommits(s: ManagedRepositoryChangeSetStore): ManagedRepositoryCommitStore[] {
    return Object.values(s.commits).sort((a, b) => a.seq_number - b.seq_number);
}

/** A file of an overlay as the agent returns it (see overlay_file). */
export interface OverlayFileContent {
    path: string;
    original: string;
    modified: string;
    original_exists: boolean;
    modified_exists: boolean;
}

/** One entry of the overlay select: the branch (overlay null) or an overlay. */
export interface OverlayOption {
    key: string;
    label: string;
    overlay: Overlay | null;
    /** The delivery is not delivered (shown from its task). */
    withdrawn?: boolean;
}

/**
 * The one current overlay of the app (null = the branch itself), shared by the code section,
 * the review section, the branch select and the file browser. Overlays exist for the active
 * branch only: a delivery (or one of its changes) that is no longer handed in is dropped, except a withdrawn
 * whole delivery, which stays readable from its task.
 */
export class OverlayStore {
    current: Overlay | null = null;
    // Overlay file contents by overlay revision + path: an overlay's commits never change.
    private fileCache = new Map<string, OverlayFileContent>();
    private fileLoading = new Map<string, Promise<void>>();
    fileErrors = new Set<string>();
    private dirCache = new Map<string, { path: string; is_dir: boolean }[]>();
    private dirLoading = new Set<string>();

    constructor(private readonly app: any) {
        makeAutoObservable(this, { app: false, fileLoading: false, dirLoading: false } as any);
        // Landed / returned / dropped deliveries and branch switches drop out of change_sets: go back
        // to the branch.
        reaction(() => this.isGone, gone => { if (gone) this.reset(); });
        // A file leaves every delivery (dropped, landed, returned, a change removed): tell the tab bars.
        reaction(() => this.deliveryFiles, now => {
            const gone = this.goneFiles(now);
            if (gone.length > 0) this.goneListeners.forEach(l => l(gone));
        }, { fireImmediately: true });
    }

    private goneListeners: ((files: GoneFile[]) => void)[] = [];

    /** Calls back with the files no delivery has any more (and whether the delivery added them). */
    onFilesGone(listener: (files: GoneFile[]) => void): () => void {
        this.goneListeners.push(listener);
        const added = this.goneListeners[this.goneListeners.length - 1];  // MobX stores a wrapped function
        return () => { this.goneListeners = this.goneListeners.filter(l => l !== added); };
    }

    /** Files of the handed-in deliveries by session; null: its changes are not loaded (unknown). */
    private get deliveryFiles(): Map<string, Map<string, boolean> | null> {
        const out = new Map<string, Map<string, boolean> | null>();
        for (const s of this.changeSets) {
            if (!s.delivered) continue;
            if (!s.loaded) { out.set(s.session_id, null); continue; }
            const files = new Map<string, boolean>();
            for (const c of deliveryCommits(s)) {
                for (const f of c.files) files.set(f.path, (files.get(f.path) ?? false) || f.entries[0]?.type === "added");
            }
            out.set(s.session_id, files);
        }
        return out;
    }

    // The last known files per delivery: a set can be republished unloaded (null) before it is gone.
    private lastFiles = new Map<string, Map<string, boolean>>();

    private goneFiles(now: Map<string, Map<string, boolean> | null>): GoneFile[] {
        const out = new Map<string, boolean>();
        for (const [id, files] of this.lastFiles) {
            const after = now.get(id);
            if (after === null) continue;  // reloading: unknown, not gone
            for (const [path, added] of files) if (!after?.has(path)) out.set(path, (out.get(path) ?? false) || added);
        }
        // Known files per delivery now (a set republished unloaded keeps what it had).
        const known = new Map<string, Map<string, boolean>>();
        for (const [id, f] of now) {
            const files = f ?? this.lastFiles.get(id);
            if (files) known.set(id, files);
        }
        this.lastFiles = known;
        // Another delivery may still have the file: it stays.
        return [...out].filter(([path]) => ![...known.values()].some(f => f.has(path)))
            .map(([path, added]) => ({ path, added }));
    }

    /** Delivered and not landed deliveries of the active branch, in hand-in order. */
    get deliveries(): DeliveryInfo[] {
        return this.changeSets.filter(s => s.delivered)
            .map(s => ({ sessionId: s.session_id, name: this.deliveryName(s.session_id), changes: deliveryCommits(s) }));
    }

    deliveryName(sessionId: string): string {
        const project = this.app.agent?.session?.project;
        const task = project?.team?.tasks.find((x: { worktree?: string }) => x.worktree === sessionId);
        if (task) return task.id;
        const session = project?.agent_sessions.find((s: { id: string }) => s.id === sessionId);
        return session?.name || sessionId.slice(0, SHORT_CHANGE_ID);
    }

    deliveryTouches(d: DeliveryInfo, path: string): boolean {
        return d.changes.some(c => c.files.some(f => f.path === path));
    }

    /** The current overlay is of a delivery that is not delivered (in progress with its task, or
     * taken back): its files stay readable. */
    get isWithdrawn(): boolean {
        const o = this.current;
        if (!o) return false;
        return this.setOf(o.sessionId)?.delivered === false;
    }

    get isGone(): boolean {
        const o = this.current;
        return !!o && this.isGoneOverlay(o);
    }

    /** The overlay's delivery or change is no longer there (landed, returned, dropped, other branch). */
    isGoneOverlay(o: Overlay): boolean {
        const s = this.setOf(o.sessionId);
        if (!s) return true;
        if (!o.changeId || !s.loaded) return false;  // not loaded yet: its changes aren't known
        return !(o.changeId in s.commits);
    }

    isActive(sessionId: string, changeId: string = ""): boolean {
        const o = this.current;
        return !!o && o.sessionId === sessionId && o.changeId === changeId;
    }

    /** Some overlay adds the file (so the branch does not have it yet). */
    isAddedInAnyOverlay(path: string): boolean {
        return this.handedIn.some(c => c.files.some(f => f.path === path && f.entries[0]?.type === "added"));
    }

    /** Shown in the branch, the file exists only in an overlay (added by a delivery, not landed). */
    isOnlyInOverlay(path: string, branchContent: string | undefined): boolean {
        // A missing file reads as empty content, so "empty and not the user's own new file" counts as missing.
        if (this.current || !this.isAddedInAnyOverlay(path)) return false;
        if (this.app.git.changes?.some((e: { path: string }) => e.path === path)) return false;
        return (branchContent ?? "") === "";
    }

    /** Name shown after the branch: the delivery short name or the short change id. */
    get name(): string | null {
        const o = this.current;
        if (!o) return null;
        return o.changeId ? o.changeId.slice(0, SHORT_CHANGE_ID) : this.deliveryName(o.sessionId);
    }

    set(sessionId: string, changeId: string = "") {
        this.current = { sessionId, changeId };
        // A delivery publishes its changes once loaded (the Review loads the expanded ones).
        const s = this.setOf(sessionId);
        if (s && !s.loaded) s.load().catch(e => console.warn("delivery load failed", e));
    }

    reset() {
        this.current = null;
    }

    /** Commit of the current overlay (null: no overlay / gone). It changes when the delivery is handed in
     * again, so whoever shows a file of the overlay reloads it by reading this. */
    get currentRev(): string | null {
        const o = this.current;
        return o ? this.revOf(o) : null;
    }

    /** Loaded content of the file in the current overlay (undefined while loading / no overlay). */
    currentFile(path: string | null): OverlayFileContent | undefined {
        const o = this.current;
        if (!o || !path) return undefined;
        const key = this.fileKey(o, path);
        return key ? this.fileCache.get(key) : undefined;
    }

    currentFileFailed(path: string | null): boolean {
        const o = this.current;
        if (!o || !path) return false;
        const key = this.fileKey(o, path);
        return !!key && this.fileErrors.has(key);
    }

    /** Direct children of a repo-relative folder ("" = root) in the current overlay; undefined while loading. */
    currentDir(dir: string): { path: string; is_dir: boolean }[] | undefined {
        const o = this.current;
        if (!o) return undefined;
        const key = this.dirKey(o, dir);
        return key ? this.dirCache.get(key) : undefined;
    }

    /** Files the current overlay changes and how (first entry of the handed-in changes). */
    get currentChanges(): Map<string, "added" | "modified" | "deleted"> {
        const out = new Map<string, "added" | "modified" | "deleted">();
        const o = this.current;
        if (!o) return out;
        const set = this.setOf(o.sessionId);
        for (const c of set ? deliveryCommits(set) : []) {
            if (o.changeId && c.change_id !== o.changeId) continue;
            for (const f of c.files) {
                if (!out.has(f.path)) out.set(f.path, (f.entries[0]?.type ?? "modified") as "added" | "modified" | "deleted");
            }
        }
        return out;
    }

    /** File status inside the current overlay (files and their folders), from the handed-in changes. */
    get currentStatus(): Map<string, "added" | "modified"> {
        const out = new Map<string, "added" | "modified">();
        const first = this.currentChanges;
        const mark = (path: string, st: "added" | "modified") => {
            if (!out.has(path) || (out.get(path) === "added" && st === "modified")) out.set(path, st);
        };
        for (const [path, st] of first) {
            if (st === "deleted") continue;
            const status = st === "added" ? "added" : "modified";
            mark(path, status);
            for (let i = path.lastIndexOf("/"); i > 0; i = path.lastIndexOf("/", i - 1)) mark(path.slice(0, i), status);
        }
        return out;
    }

    /** Reads an image's bytes (base64) in the current overlay, for ImagePreview; null: no overlay. */
    imageLoader(path: string, maxSize: number): (() => Promise<string>) | null {
        const o = this.current;
        const ws = this.workspace;
        if (!o || !ws) return null;
        return async () => {
            const f = await ws.overlay_file(o.sessionId, o.changeId, path, maxSize, true) as OverlayFileContent;
            if (!f.modified_exists) throw new Error("");  // gone in the overlay: ImagePreview shows its error
            return f.modified;
        };
    }

    /** Fetch the file of the current overlay (no-op when cached or already loading). */
    async loadFile(path: string) {
        const o = this.current;
        const ws = this.workspace;
        if (!o || !ws) return;
        const key = this.fileKey(o, path);
        if (!key || this.fileCache.has(key)) return;
        const loading = this.fileLoading.get(key);
        if (loading) return loading;
        const load = (async () => {
            try {
                const f = await ws.overlay_file(o.sessionId, o.changeId, path) as OverlayFileContent;
                runInAction(() => { this.fileCache.set(key, f); this.fileErrors.delete(key); });
            } catch {
                // "overlay is gone" and other failures: the change_sets refresh drops a gone overlay.
                runInAction(() => { this.fileErrors.add(key); });
            } finally {
                this.fileLoading.delete(key);
            }
        })();
        this.fileLoading.set(key, load);
        return load;
    }

    async loadDir(dir: string) {
        const o = this.current;
        const ws = this.workspace;
        if (!o || !ws) return;
        const key = this.dirKey(o, dir);
        if (!key || this.dirCache.has(key) || this.dirLoading.has(key)) return;
        this.dirLoading.add(key);
        try {
            const entries = await ws.overlay_dir(o.sessionId, o.changeId, dir) as { path: string; is_dir: boolean }[];
            runInAction(() => { this.dirCache.set(key, entries.map(e => ({ path: e.path, is_dir: e.is_dir }))); });
        } catch {
            // Gone overlay: the change_sets refresh drops it and the tree shows the branch again.
        } finally {
            this.dirLoading.delete(key);
        }
    }

    /** Contents of the current overlay's changed files for the code search (loaded through the cache above;
     * at most *max* files): path -> content, or null when the overlay deletes the file. Undefined when no overlay. */
    async searchContents(max: number = 200): Promise<Map<string, string | null> | undefined> {
        const o = this.current;
        if (!o) return undefined;
        const changes = [...this.currentChanges].slice(0, max);
        await Promise.all(changes.filter(([, st]) => st !== "deleted").map(([path]) => this.loadFile(path)));
        const out = new Map<string, string | null>();
        for (const [path, st] of changes) {
            if (st === "deleted") { out.set(path, null); continue; }
            const key = this.fileKey(o, path);
            const f = key ? this.fileCache.get(key) : undefined;
            if (f) out.set(path, f.modified_exists ? f.modified : null);
        }
        return out;
    }

    /** Paths (and their folders) changed by any overlay: the grey mark in branch mode. */
    get anyOverlayMarks(): Set<string> {
        const out = new Set<string>();
        for (const path of this.changedPathsAnyOverlay) {
            out.add(path);
            for (let i = path.lastIndexOf("/"); i > 0; i = path.lastIndexOf("/", i - 1)) out.add(path.slice(0, i));
        }
        return out;
    }

    // ---- per-file knowledge --------------------------------------------------------------

    /** Paths changed by any overlay (grey mark in branch mode). */
    get changedPathsAnyOverlay(): Set<string> {
        const out = new Set<string>();
        for (const c of this.handedIn) for (const f of c.files) out.add(f.path);
        return out;
    }

    /** Select entries for a file: the branch, the deliveries that change it, and the active
     * overlay even when it does not change the file. Empty when there is nothing to choose. */
    optionsFor(path: string | null, branchLabel: string): OverlayOption[] {
        if (!path) return [];
        const out: OverlayOption[] = [];
        for (const d of this.deliveries) {
            const active = this.isActive(d.sessionId);
            if (active || this.deliveryTouches(d, path)) {
                out.push({ key: d.sessionId, label: d.name, overlay: { sessionId: d.sessionId, changeId: "" } });
            }
            if (this.current && this.current.sessionId === d.sessionId && this.current.changeId) {
                out.push({ key: `${d.sessionId}:${this.current.changeId}`, label: this.current.changeId.slice(0, SHORT_CHANGE_ID), overlay: this.current });
            }
        }
        // A withdrawn delivery is not in the list of deliveries, but stays selectable while shown.
        const cur = this.current;
        if (cur && this.isWithdrawn) {
            out.push({ key: this.optionKey(), label: this.deliveryName(cur.sessionId), overlay: cur, withdrawn: true });
        }
        if (!out.length) return [];
        return [{ key: "", label: branchLabel, overlay: null }, ...out];
    }

    optionKey(): string {
        const o = this.current;
        return o ? (o.changeId ? `${o.sessionId}:${o.changeId}` : o.sessionId) : "";
    }

    private get workspace(): ManagedRepositoryWorkspaceStore | null {
        const c = this.app.agent?.session?.container;
        if (c instanceof ManagedRepositorySessionStore) return c.workspace ?? null;
        return null;
    }

    /** The branch's deliveries with changes: delivered ones and withdrawn ones. */
    private get changeSets(): ManagedRepositoryChangeSetStore[] {
        if (this.app.state.vaultMode) return [];
        return Object.values(this.workspace?.change_sets ?? {}).filter(s => s.count > 0);
    }

    /** The handed-in changes of the delivered deliveries. */
    private get handedIn(): ManagedRepositoryCommitStore[] {
        return this.changeSets.filter(s => s.delivered).flatMap(deliveryCommits);
    }

    private setOf(sessionId: string): ManagedRepositoryChangeSetStore | undefined {
        return this.changeSets.find(s => s.session_id === sessionId);
    }

    // ---- file content --------------------------------------------------------------------

    /** Identifies the overlay's commit: the content cache is valid while it stays the same. */
    private revOf(o: Overlay): string | null {
        const s = this.setOf(o.sessionId);
        if (!s) return null;
        if (o.changeId) return s.commits[o.changeId]?.commit_id ?? null;
        return s.tip || null;
    }

    private fileKey(o: Overlay, path: string): string | null {
        const rev = this.revOf(o);
        return rev ? `${o.sessionId}\0${o.changeId}\0${rev}\0${path}` : null;
    }

    // ---- folder listing (tracked files only) ----------------------------------------------

    private dirKey(o: Overlay, dir: string): string | null {
        const rev = this.revOf(o);
        return rev ? `${o.sessionId}\0${o.changeId}\0${rev}\0${dir}` : null;
    }
}
