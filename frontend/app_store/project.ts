import { attachmentFiles } from "./attachment_files";
import { makeAutoObservable, reaction } from "mobx";
import { EntityRepository } from "@/app_store/stream/entity_repository";


export interface Project {
    id: string;
    account_id: string;
    name: string;
    description: string;
    code: string;
    relative_path: string;
    // Managed project: the repository it was cloned from (git URL or local repo path).
    repo_url?: string;
    open_tabs?: string[];
    active_tab_path?: string;
    open_tabs_mobile?: string[];
    active_tab_path_mobile?: string;
    open_tabs_review?: string[];
    active_tab_path_review?: string;
    open_tabs_review_mobile?: string[];
    active_tab_path_review_mobile?: string;
    selected_branch?: string;
    deployment_env?: string;
    deploy_output_scale?: number;
    deploy_output_scale_mobile?: number;
    // Agent pane: last tab the user opened (session id or "member:<id>") and the open member tabs.
    agent_last_tab?: string;
    agent_member_tabs?: string[];
    // Agent pane: the row of tool cards is folded, on desktop and on mobile.
    agent_tools_folded?: boolean;
    agent_tools_folded_mobile?: boolean;
    // Order of the tabs the server lists; absent until the server keeps them.
    agent_session_order?: string[];
    terminal_order?: string[];
    // Unix ms of the last time the user opened this project (0 / missing = never).
    last_used_at?: number;
    created_at: string;
    updated_at: string | number;
    is_deleted?: boolean;
}


export class ProjectStore {
    root: any;
    repository = new EntityRepository<Project>("id");
    // The project the user last asked to have open, independent of whether the backend
    // has confirmed it yet. selectedProjectId (below) is the confirmed one and resets to
    // null on every reconnect (a fresh Session starts with no project selected) -- this is
    // the only thing that lets the reconnect reaction below know what to re-select.
    private _desiredProjectId: string | null = null;

    constructor(root: any) {
        this.root = root;
        makeAutoObservable(this, { repository: false, root: false });

        // AgentStore hands out a fresh, empty `session` on every (re)connect (a new
        // websocket connection means a new server-side Session) -- re-select so the
        // currently-open project's container comes back instead of staying empty.
        // Optional chaining: ProjectStore is constructed before AgentStore (see
        // @/app_store/index.ts), so `root.agent` doesn't exist yet on this first call.
        reaction(
            () => this.root.agent?.isConnected,
            (isConnected: boolean | undefined) => {
                if (isConnected && this._desiredProjectId) this._openProject(this._desiredProjectId);
            }
        );
    }

    get all(): Project[] {
        return this.repository.active.map(e => e.value);
    }

    // Most recently opened projects, newest first. Never-opened ones sort last (newest created first).
    recentProjects(limit: number): Project[] {
        return [...this.all]
            .sort((a, b) =>
                (b.last_used_at ?? 0) - (a.last_used_at ?? 0)
                || String(b.created_at).localeCompare(String(a.created_at)))
            .slice(0, limit);
    }

    get isSelectingProject(): boolean {
        return this._desiredProjectId !== null && this._desiredProjectId !== this.selectedProjectId;
    }

    get selectedProjectId(): string | null {
        const managedUrl: string | null | undefined = this.root.agent?.session?.project?.managed_repo_url;
        if (managedUrl) {
            return this.all.find(p => p.repo_url === managedUrl)?.id ?? null;
        }
        const projectPath: string | null | undefined = this.root.agent?.session?.project?.path;
        if (!projectPath) return null;
        let best: Project | null = null;
        for (const project of this.all) {
            if (project.repo_url) continue;
            const rel = project.relative_path;
            if (!rel) continue;
            if (projectPath === rel || projectPath.endsWith("/" + rel)) {
                if (!best || rel.length > best.relative_path.length) best = project;
            }
        }
        return best?.id ?? null;
    }

    get selectedEntity() {
        if (!this.selectedProjectId) return null;
        return this.repository.get(this.selectedProjectId);
    }

    get selectedProject(): Project | null {
        return this.selectedEntity?.value ?? null;
    }

    findByRelativePath(relativePath: string): Project | undefined {
        return this.all.find(p => !p.repo_url && p.relative_path === relativePath);
    }

    findByRepoUrl(repoUrl: string): Project | undefined {
        return this.all.find(p => p.repo_url === repoUrl);
    }

    // User-initiated open: records the last-used time, then opens.
    async selectProject(id: string) {
        this.repository.get(id)?.update({ last_used_at: Date.now() });
        return this._openProject(id);
    }

    closeProject() {
        this._desiredProjectId = null;
        attachmentFiles.clear();
        this.root.agent.session.unselect_project();
    }

    // Remove from the dashboard (soft delete); the folder / managed repository on the agent is kept.
    hide(id: string) {
        if (this.selectedProjectId === id) this.closeProject();
        if (this._desiredProjectId === id) this._desiredProjectId = null;
        this.repository.delete(id);
    }

    updateCode(code: string) {
        const entity = this.selectedEntity;
        if (!entity) return;
        entity.update({ code });
    }

    updateOpenTabs(tabPaths: string[], activePath: string | null, mobile: boolean = false) {
        const entity = this.selectedEntity;
        if (!entity) return;
        if (mobile) {
            entity.update({ open_tabs_mobile: tabPaths, active_tab_path_mobile: activePath ?? "" });
        } else {
            entity.update({ open_tabs: tabPaths, active_tab_path: activePath ?? "" });
        }
    }

    updateReviewOpenTabs(tabPaths: string[], activePath: string | null, mobile: boolean = false) {
        const entity = this.selectedEntity;
        if (!entity) return;
        if (mobile) {
            entity.update({ open_tabs_review_mobile: tabPaths, active_tab_path_review_mobile: activePath ?? "" });
        } else {
            entity.update({ open_tabs_review: tabPaths, active_tab_path_review: activePath ?? "" });
        }
    }

    setSelectedBranch(branch: string | null) {
        const entity = this.selectedEntity;
        if (!entity) return;
        entity.update({ selected_branch: branch ?? "" });
    }

    setDeploymentEnv(env: string) {
        const entity = this.selectedEntity;
        if (!entity) return;
        entity.update({ deployment_env: env });
    }

    setDeployOutputScale(scale: number, mobile: boolean = false) {
        const entity = this.selectedEntity;
        if (!entity) return;
        if (mobile) {
            entity.update({ deploy_output_scale_mobile: scale });
        } else {
            entity.update({ deploy_output_scale: scale });
        }
    }

    // Agent pane tabs: save only real changes (every save is a project update pushed to all clients).
    setAgentLastTab(tabId: string) {
        const entity = this.selectedEntity;
        if (!entity || (entity.value.agent_last_tab ?? "") === tabId) return;
        entity.update({ agent_last_tab: tabId });
    }

    setAgentToolsFolded(folded: boolean, mobile: boolean) {
        this.selectedEntity?.update(mobile ? { agent_tools_folded_mobile: folded } : { agent_tools_folded: folded });
    }

    setAgentMemberTabs(memberIds: string[]) {
        const entity = this.selectedEntity;
        if (!entity) return;
        const prev = entity.value.agent_member_tabs ?? [];
        if (prev.length === memberIds.length && prev.every((id, i) => id === memberIds[i])) return;
        entity.update({ agent_member_tabs: memberIds });
    }

    setAgentSessionOrder(sessionIds: string[]) {
        this.selectedEntity?.update({ agent_session_order: sessionIds });
    }

    setTerminalOrder(terminalIds: string[]) {
        this.selectedEntity?.update({ terminal_order: terminalIds });
    }

    create(name: string, relativePath: string = "", repoUrl: string = ""): Promise<void> | undefined {
        const accountId = this.root.account.account?.id;
        if (!accountId) return;
        const id = crypto.randomUUID();
        const project: Project = {
            id,
            account_id: accountId,
            name,
            description: "",
            code: "",
            relative_path: relativePath,
            repo_url: repoUrl,
            created_at: new Date().toISOString(),
            // Same numeric form (Unix seconds) that Entity.update() and sync use: an ISO string
            // here never compares greater/less than the numbers, so a later delete would be lost.
            updated_at: Date.now() / 1000,
        };
        const entity = this.repository.addRemote(project);
        // Not entity.remoteValue: while a sync request is in flight the repository is frozen and
        // addRemote() parks the value as pending, leaving remoteValue null (an empty project).
        entity.update(project);
        // A new managed project starts with the setup of its team; plain folders have none.
        if (repoUrl) this.root.state.openSetupWizard(id);
        return this.selectProject(id);
    }

    private async _openProject(id: string) {
        if (id !== this.selectedProjectId) attachmentFiles.clear();
        this._desiredProjectId = id;

        const project = this.repository.get(id)?.value;
        if (!project || !this.root.agent.isConnected) return;
        try {
            await this.root.agent.useLazyTaskHistory();
            if (this._desiredProjectId !== id) return;
            if (project.repo_url) {
                // Managed project: cloned and driven by jj on the agent (first open imports it).
                await this.root.agent.session.select_managed_project(project.repo_url);
            } else {
                await this.root.agent.session.select_project(project.relative_path);
            }
        } catch (e) {
            // Don't stay "selecting" (overlay) or retry this project on every reconnect.
            if (this._desiredProjectId === id) this._desiredProjectId = null;
            throw e;
        }
    }
}
