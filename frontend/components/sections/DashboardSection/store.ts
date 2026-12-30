import { reaction } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import type { Project } from "@/app_store/project";
import { t } from "@/i18n";
import type { CloneJobStore } from "@/app_store/agent";
import { MANAGE_KEYS, NO_KEY, listedKey, sshKeyOptions } from "@/app_store/ssh_key_options";


// "github.com/owner/repo.git" / "git@host:owner/repo" / "/abs/path/repo" -> "repo"
export function repoNameFromUrl(url: string): string {
    const trimmed = url.trim().replace(/\/+$/, "").replace(/\.git$/, "");
    const last = trimmed.split(/[/:]/).filter(Boolean).pop();
    return last || "repository";
}


// The address without what may be secret: the login of http(s), a password, the query.
function withoutLogin(url: string): string {
    if (!url.includes("://")) return url;
    return url.replace(/^(https?:\/\/)[^/?#]*@/i, "$1").replace(/^(\w+:\/\/[^/?#:@]*):[^/?#]*@/, "$1@").replace(/\?.*/, "");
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
    // Technical text behind a plain error (shown secondary); null when the error is its own text.
    errorDetail: string | null = null;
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

    private _disposers: (() => void)[] = [];

    constructor() {
        initComponentStore(this, { _disposers: false });
        // A page reloaded during a clone finds the clone on the agent: show it again, and when it
        // ends while no call of this page waits for it, finish it here (first tab to claim wins).
        this._disposers.push(
            reaction(() => this.runningJob?.repo_url ?? null, url => {
                if (url && !this.cloneUrl.trim()) this.cloneUrl = withoutLogin(url);
            }, { fireImmediately: true }),
            reaction(() => this.finishedJob, job => {
                if (job) this._finishUnattended(job);
            }, { fireImmediately: true }),
        );
    }

    dispose() {
        this._disposers.forEach(d => d());
        this._disposers = [];
    }

    private get jobs(): CloneJobStore[] {
        return Object.values(appStore.agent.session?.clones?.jobs ?? {});
    }

    // Clone job of the URL in the field (or, while the field is empty, a running one).
    get job(): CloneJobStore | null {
        const url = this.cloneUrl.trim();
        return this.jobs.find(j => j.repo_url === url)
            ?? this.jobs.find(j => j.status === "cloning" && withoutLogin(j.repo_url) === url)
            ?? (url ? null : this.runningJob);
    }

    get runningJob(): CloneJobStore | null {
        return this.jobs.find(j => j.status === "cloning") ?? null;
    }

    private get finishedJob(): CloneJobStore | null {
        if (this.cloning) return null;
        return this.jobs.find(j => j.status !== "cloning") ?? null;
    }

    get cloneRunning(): boolean {
        return this.cloning || this.job?.status === "cloning";
    }

    // Phase label of the running clone ("Starting…" before the first figures).
    get cloneStatusText(): string {
        const phase = this.job?.phase ?? "";
        return t(({
            receiving: "dashboard_clone_phase_receiving",
            resolving: "dashboard_clone_phase_resolving",
            checkout: "dashboard_clone_phase_checkout",
        } as const)[phase as "receiving"] ?? "dashboard_clone_phase_start");
    }

    // 0..1 of the running phase; null: no figure (indeterminate bar).
    get cloneFraction(): number | null {
        const p = this.job?.progress;
        return this.job?.phase && typeof p === "number" ? p / 100 : null;
    }

    cancelClone() {
        return this.job?.cancel();
    }

    private async _finishUnattended(job: CloneJobStore) {
        const { status, error, repo_url: url } = job;
        // Fails when another page took the job off the list first.
        if (!(await job.claim().catch(() => false))) return;
        if (status === "done") {
            this.openingProjectId = "new";
            try {
                await this._openCloned(url);
            } catch (e: any) {
                this._setError(e);
            } finally {
                this.openingProjectId = null;
            }
        } else if (status === "failed") {
            this.cloneUrl ||= withoutLogin(url);
            this._mode ??= "new";
            this._setError(error ?? "");
        }
    }

    private _openCloned(url: string) {
        const existing = appStore.project.findByRepoUrl(url);
        if (existing) return appStore.project.selectProject(existing.id);
        return appStore.project.create(repoNameFromUrl(url), "", url);
    }

    private _setError(e: any) {
        const detail: string = (e?.message ?? String(e)).trim();
        this.error = t("dashboard_clone_failed");
        this.errorDetail = detail || null;
    }

    get mode(): DashboardMode {
        return this._mode ?? (this.projects.length && !this.runningJob ? "recent" : "new");
    }

    setMode(mode: DashboardMode) {
        this._mode = mode;
        this.dismissError();
        this.createError = null;
    }

    // Most recently used first.
    get projects(): Project[] {
        const projects = appStore.project.recentProjects(appStore.project.all.length);
        const held = this.heldOrder;
        return held ? projects.sort((a, b) => held.indexOf(a.id) - held.indexOf(b.id)) : projects;
    }

    // New shown over existing projects although nobody picked it: a running clone holds it there.
    get isNewUnpicked(): boolean {
        return this._mode === null && this.mode === "new" && this.projects.length > 0;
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
        this.dismissError();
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
        return this.openingProjectId !== null || this.cloneRunning;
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
                await appStore.agent.useLazyTaskHistory();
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
        this.errorDetail = null;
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
        this.dismissError();
        try {
            // Import first (with the chosen key; a no-op when already imported), so a failed
            // clone leaves no project behind.
            await appStore.agent.useLazyTaskHistory();
            await appStore.agent.session.select_managed_project(url, this.effectiveCloneKey || null, false, true);
            // Read now: opening the project below asks the agent again, which resets it.
            const container = appStore.agent.session.container;
            const earlierWork = container?._entity_class_name === "ManagedRepositorySession" && container.earlier_work === true;
            const job = this.job;
            // A clone shows as a job: only the first claimer (maybe a reloaded page) makes the project.
            if (existing) await appStore.project.selectProject(existing.id);
            else if (!job || await job.claim()) await appStore.project.create(repoNameFromUrl(url), "", url);
            if (earlierWork) appStore.state.setEarlierWorkNotice(appStore.project.findByRepoUrl(url)?.id ?? null);
            this.cloneUrl = "";
        } catch (e: any) {
            const job = this.job;
            if (job && job.status !== "cloning") {
                const { status } = job;
                // Clears how it ended off the list; fails when another page took it first.
                const taken = await job.claim().then(() => false, () => true);
                // A failed clone is told here whoever took it.
                if (status === "failed" || (status === "done" && !taken)) this._setError(e);
            } else {
                this._setError(e);
            }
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
        this.dismissError();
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
