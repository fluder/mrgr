import { makeAutoObservable, runInAction } from "mobx";

export interface ManagedRemote {
    remote_url: string | null;
    active_key: string | null;
}

/** What the agent has stored for the managed projects now: repo_url stays the address a project
 *  was opened with, its remote and key may have changed since. */
export class ManagedRemotesStore {
    // By repo_url; a project the agent does not know is missing.
    byUrl: Record<string, ManagedRemote> = {};
    // The key waiting for "remove", with the projects that use it (null: not answered yet).
    keyUse: { keyId: string; projects: string[] | null; failed: boolean } | null = null;

    constructor(private readonly app: any) {
        makeAutoObservable(this, { app: false } as any, { autoBind: true });
    }

    // null: no answer.
    async load(): Promise<Record<string, ManagedRemote> | null> {
        const session = this.app.agent.session;
        const urls = this.app.project.all.flatMap((p: { repo_url?: string }) => p.repo_url ? [p.repo_url] : []);
        if (!session || !this.app.agent.isConnected) return null;
        if (!urls.length) return {};
        try {
            const remotes: Record<string, ManagedRemote> = await session.managed_remotes(urls);
            runInAction(() => { this.byUrl = remotes; });
            return remotes;
        } catch (e) {
            console.error("managed_remotes failed", e);
            return null;
        }
    }

    async findKeyUse(keyId: string) {
        this.keyUse = { keyId, projects: null, failed: false };
        const asked = this.keyUse;
        const remotes = await this.load();
        runInAction(() => {
            // Closed, or asked again meanwhile.
            if (this.keyUse !== asked) return;
            if (!remotes) {
                asked.failed = true;
                return;
            }
            asked.projects = this.app.project.all
                .filter((p: { repo_url?: string }) => p.repo_url && remotes[p.repo_url]?.active_key === keyId)
                .map((p: { name: string }) => p.name);
        });
    }

    clearKeyUse() {
        this.keyUse = null;
    }
}
