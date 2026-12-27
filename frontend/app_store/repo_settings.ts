import { makeAutoObservable, runInAction } from "mobx";
import { ManagedRepositorySessionStore } from "@/app_store/agent";
import { MANAGE_KEYS, NO_KEY, listedKey } from "@/app_store/ssh_key_options";

type Pending = "check" | "remove";

/** The Repository settings dialog of a managed project. Kept here, not in the view: a check of a
 *  remote goes on for up to 90 s, also when the dialog is closed, and must block a second one. */
export class RepoSettingsStore {
    // Project the dialog is open for; null: closed.
    openFor: string | null = null;
    editing: boolean = false;
    confirmingRemove: boolean = false;
    address: string = "";
    // Key chosen in the address form, stored by Save.
    private draftKey: string = NO_KEY;
    // Key chosen outside the form, shown until the agent has stored or refused it.
    private pendingKey: string | null = null;
    error: string | null = null;
    // Call in flight, per project.
    private pendingCalls: Record<string, Pending> = {};

    constructor(private readonly app: any) {
        makeAutoObservable(this, { app: false } as any, { autoBind: true });
    }

    get repo(): ManagedRepositorySessionStore | null {
        const c = this.app.agent.session?.container;
        return c instanceof ManagedRepositorySessionStore ? c : null;
    }

    // Closed by itself when another project is opened.
    get isOpen(): boolean {
        return this.openFor !== null && this.openFor === this.app.project.selectedProjectId && this.repo !== null;
    }

    get remoteUrl(): string | null {
        return this.repo?.remote_url ?? null;
    }

    // A managed project nothing was connected to yet.
    get lacksRemote(): boolean {
        return this.repo !== null && this.remoteUrl === null;
    }

    get pending(): Pending | null {
        return (this.openFor !== null && this.pendingCalls[this.openFor]) || null;
    }

    get isConnected(): boolean {
        return this.app.agent.isConnected;
    }

    get key(): string {
        return listedKey(this.editing ? this.draftKey : this.pendingKey ?? this.repo?.active_key);
    }

    get canSave(): boolean {
        return !this.pending && this.isConnected && this.address.trim().length > 0;
    }

    open() {
        const id = this.app.project.selectedProjectId;
        if (!id || !this.repo) return;
        this.openFor = id;
        // A running check keeps its form.
        if (this.pendingCalls[id]) return;
        this.editing = false;
        this.confirmingRemove = false;
        this.pendingKey = null;
        this.error = null;
    }

    close() {
        this.openFor = null;
    }

    edit() {
        if (this.pending) return;
        this.draftKey = listedKey(this.repo?.active_key);
        this.address = this.remoteUrl ?? "";
        this.error = null;
        this.editing = true;
    }

    cancelEdit() {
        if (this.pending) return;
        this.editing = false;
        this.error = null;
    }

    changeAddress(value: string) {
        this.address = value;
        this.error = null;
    }

    changeKey(value: string | null) {
        if (value === MANAGE_KEYS) {
            this.app.state.requestSettings("ssh-keys");
            return;
        }
        const key = value ?? NO_KEY;
        if (this.editing) {
            this.draftKey = key;
            this.error = null;
            return;
        }
        const repo = this.repo;
        if (!repo || this.pending || !this.isConnected || key === this.key) return;
        this.pendingKey = key;
        // An empty address keeps the one the project has.
        return this.run("check", () => repo.set_remote("", key));
    }

    save() {
        const repo = this.repo;
        if (!repo || !this.canSave) return;
        const address = this.address.trim();
        const key = this.key;
        return this.run("check", () => repo.set_remote(address, key));
    }

    askRemove() {
        if (this.pending) return;
        this.confirmingRemove = true;
    }

    cancelRemove() {
        this.confirmingRemove = false;
    }

    remove() {
        const repo = this.repo;
        this.confirmingRemove = false;
        if (!repo || this.pending) return;
        return this.run("remove", () => repo.remove_remote());
    }

    private async run(kind: Pending, call: () => Promise<unknown>) {
        const id = this.openFor!;
        this.pendingCalls[id] = kind;
        this.error = null;
        let error: string | null = null;
        try {
            await call();
        } catch (e: any) {
            error = e?.message || String(e);
        }
        runInAction(() => {
            delete this.pendingCalls[id];
            // The answer belongs to the project it was asked for.
            if (this.openFor !== id) return;
            this.pendingKey = null;
            this.error = error;
            if (!error) this.editing = false;
        });
    }
}
