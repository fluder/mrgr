import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import type { Project } from "@/app_store/project";
import { t } from "@/i18n";


// "github.com/owner/repo.git" / "git@host:owner/repo" / "/abs/path/repo" -> "repo"
export function repoNameFromUrl(url: string): string {
    const trimmed = url.trim().replace(/\/+$/, "").replace(/\.git$/, "");
    const last = trimmed.split(/[/:]/).filter(Boolean).pop();
    return last || "repository";
}


export type DashboardMode = "recent" | "new" | "browse";

// SelectInput value of the "manage keys" entry (opens Settings > SSH keys instead of selecting).
export const MANAGE_KEYS = "__manage_keys__";
const NO_KEY = "";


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
    }

    // Most recently used first.
    get projects(): Project[] {
        const projects = appStore.project.recentProjects(appStore.project.all.length);
        const held = this.heldOrder;
        return held ? projects.sort((a, b) => held.indexOf(a.id) - held.indexOf(b.id)) : projects;
    }

    get sshKeyOptions(): { title: string; value: string }[] {
        const keys = Object.values(appStore.agent.session?.ssh_keys?.keys ?? {});
        return [
            { title: t("dashboard_clone_key_none"), value: NO_KEY },
            ...keys.map(k => ({ title: k.name.trim() || k.id, value: k.id })),
            { title: t("dashboard_clone_key_manage"), value: MANAGE_KEYS },
        ];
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

    // A key removed in settings meanwhile falls back to "no key".
    get effectiveCloneKey(): string {
        const keys = appStore.agent.session?.ssh_keys?.keys ?? {};
        return this.cloneKey && keys[this.cloneKey] ? this.cloneKey : NO_KEY;
    }

    askRemove(project: Project) {
        if (this.isBusy) return;
        this.removing = project;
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

    projectSubtitle(project: Project): string {
        return project.repo_url || project.relative_path || "";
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
