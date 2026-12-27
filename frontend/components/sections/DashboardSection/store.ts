import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import type { Project } from "@/app_store/project";
import { MANAGE_KEYS, NO_KEY, listedKey, sshKeyOptions } from "@/app_store/ssh_key_options";


// "github.com/owner/repo.git" / "git@host:owner/repo" / "/abs/path/repo" -> "repo"
export function repoNameFromUrl(url: string): string {
    const trimmed = url.trim().replace(/\/+$/, "").replace(/\.git$/, "");
    const last = trimmed.split(/[/:]/).filter(Boolean).pop();
    return last || "repository";
}


export type DashboardMode = "recent" | "new" | "browse";


export class DashboardSectionStore {
    // null: not chosen yet -> recent projects when there are any, else the clone form.
    private _mode: DashboardMode | null = null;
    selectedPath: string | null = null;
    selectedIsDir: boolean = false;
    cloneUrl: string = "";
    // Project being opened (first open of a managed project imports the repository).
    openingProjectId: string | null = null;
    error: string | null = null;
    cloning: boolean = false;
    // Name typed under "Empty project".
    newName: string = "";
    creating: boolean = false;
    // Why the last Create failed; shown beside its button, so the forms do not move.
    createError: string | null = null;
    // Address of the last Create that did not finish: the same name goes on with it instead of a second project.
    private unfinished: { name: string; url: string } | null = null;
    // SSH key (catalog id) to clone with; "" = none.
    cloneKey: string = NO_KEY;
    // Project waiting for the "remove from dashboard" confirmation.
    removing: Project | null = null;
    // Ids in the order shown when an open began: the list must not reorder under the clicked row.
    private heldOrder: string[] | null = null;

    constructor() {
        initComponentStore(this);
    }

    get mode(): DashboardMode {
        return this._mode ?? (this.projects.length ? "recent" : "new");
    }

    setMode(mode: DashboardMode) {
        this._mode = mode;
        this.error = null;
        this.createError = null;
    }

    // Most recently used first.
    get projects(): Project[] {
        const projects = appStore.project.recentProjects(appStore.project.all.length);
        const held = this.heldOrder;
        return held ? projects.sort((a, b) => held.indexOf(a.id) - held.indexOf(b.id)) : projects;
    }

    get sshKeyOptions(): { title: string; value: string }[] {
        return sshKeyOptions();
    }

    changeCloneKey(value: string | null) {
        if (value === MANAGE_KEYS) {
            appStore.state.requestSettings("ssh-keys");
            return;
        }
        this.cloneKey = value ?? NO_KEY;
    }

    changeCloneUrl(v: string) {
        this.cloneUrl = v;
        this.error = null;
    }

    get effectiveCloneKey(): string {
        return listedKey(this.cloneKey);
    }

    askRemove(project: Project) {
        if (this.isBusy) return;
        this.removing = project;
        // The confirmation goes by the stored remote, which may have changed since the list was shown.
        void appStore.managedRemotes.load();
    }

    cancelRemove() {
        this.removing = null;
    }

    // Hides the project from the dashboard only: its folder / managed repository stays on the agent.
    confirmRemove() {
        const project = this.removing;
        this.removing = null;
        if (project) appStore.project.hide(project.id);
    }

    get isBusy(): boolean {
        return this.openingProjectId !== null;
    }

    isManaged(project: Project): boolean {
        return !!project.repo_url;
    }

    get canClone(): boolean {
        return this.cloneUrl.trim().length > 0 && !this.isBusy && appStore.agent.isConnected;
    }

    changeNewName(v: string) {
        this.newName = v;
        this.createError = null;
    }

    get canCreate(): boolean {
        return this.newName.trim().length > 0 && !this.isBusy && appStore.agent.isConnected;
    }

    // A project without a remote: the agent makes up its address (a new one on every call).
    async createEmptyProject() {
        const name = this.newName.trim();
        if (!this.canCreate) return;
        this.openingProjectId = "new";
        this.creating = true;
        this.dismissError();
        this.createError = null;
        try {
            const session = appStore.agent.session;
            if (this.unfinished?.name !== name) {
                const url: string = await session.new_project_url(name);
                this.unfinished = { name, url };
            }
            const url = this.unfinished.url;
            const made = appStore.project.findByRepoUrl(url);
            if (made) {
                // The row is there, only opening it failed.
                await appStore.project.selectProject(made.id);
            } else {
                // Make it first, so a refused name or a failed creation leaves no project behind.
                // Safe to repeat: a repository that is already there is opened as it is.
                await session.select_managed_project(url, null, true);
                await appStore.project.create(name, "", url);
            }
            this.unfinished = null;
            this.newName = "";
        } catch (e: any) {
            this.createError = e?.message ?? String(e);
        } finally {
            this.openingProjectId = null;
            this.creating = false;
        }
    }

    // Changes when the list of addresses to ask about does.
    get managedUrls(): string {
        return this.projects.map(p => p.repo_url).filter(Boolean).sort().join("\n");
    }

    onFileBrowserSelect(path: string | null, isDir: boolean) {
        this.selectedPath = path;
        this.selectedIsDir = path !== null && isDir;
    }

    dismissError() {
        this.error = null;
    }

    selectProject(id: string) {
        if (this.isBusy) return;
        return this._open(id, () => appStore.project.selectProject(id));
    }

    // Clone any external repository as a managed project (jj on the agent; the remote stays plain git).
    async cloneRepository() {
        const url = this.cloneUrl.trim();
        if (!this.canClone) return;
        const existing = appStore.project.findByRepoUrl(url);
        this.openingProjectId = existing?.id ?? "new";
        this.cloning = true;
        this.error = null;
        try {
            // Import first (with the chosen key; a no-op when already imported), so a failed
            // clone leaves no project behind.
            await appStore.agent.session.select_managed_project(url, this.effectiveCloneKey || null);
            if (existing) await appStore.project.selectProject(existing.id);
            else await appStore.project.create(repoNameFromUrl(url), "", url);
            this.cloneUrl = "";
        } catch (e: any) {
            this.error = e?.message ?? String(e);
        } finally {
            this.openingProjectId = null;
            this.cloning = false;
        }
    }

    // Plain folder project (PhysicalRepository / sandbox): agents work directly in the folder.
    openSelectedAsProject() {
        if (!this.selectedPath || !this.selectedIsDir || this.isBusy) return;
        const existing = appStore.project.findByRelativePath(this.selectedPath);
        if (existing) return this.selectProject(existing.id);
        const name = this.selectedPath.split("/").filter(Boolean).pop() ?? "project";
        return this._open("new", () => appStore.project.create(name, this.selectedPath!));
    }

    // Import the selected folder's repository (its origin remote, else the folder itself) as managed.
    async openSelectedAsManaged() {
        if (!this.selectedPath || !this.selectedIsDir || this.isBusy) return;
        const path = this.selectedPath;
        await this._open("new", async () => {
            const url: string = await appStore.agent.session.managed_repo_url_for(path);
            const existing = appStore.project.findByRepoUrl(url);
            if (existing) return appStore.project.selectProject(existing.id);
            const name = path.split("/").filter(Boolean).pop() ?? repoNameFromUrl(url);
            return appStore.project.create(name, "", url);
        });
    }

    private async _open(id: string, run: () => Promise<any> | undefined) {
        this.heldOrder = this.projects.map(p => p.id);
        this.openingProjectId = id;
        this.error = null;
        try {
            await run();
        } catch (e: any) {
            this.error = e?.message ?? String(e);
        } finally {
            this.openingProjectId = null;
            this.heldOrder = null;
        }
    }
}
