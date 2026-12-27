import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { PhysicalRepositoryStore, ManagedRepositorySessionStore } from "@/app_store/agent";
import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";
import { activeTechDebt } from "@/app_store/tech_debt";
import { t } from "@/i18n";

export class BranchSelectStore {
    showDialog: boolean = false;
    newBranchName: string = "";
    isCreatingBranch: boolean = false;
    isDropdownOpen: boolean = false;
    dropdownTop: number = 0;
    dropdownLeft: number = 0;
    searchText: string = "";
    confirmBranch: string | null = null;
    resetDialogOpen: boolean = false;
    actionsMenuStore = new ContextMenuStore();
    // Offer the "Tech debt" virtual item (only the code section's explorer can show it).
    enableTechDebt: boolean = false;

    constructor() {
        initComponentStore(this);
    }

    get vaultSelected(): boolean { return appStore.state.vaultMode; }

    get techDebtAvailable(): boolean { return this.enableTechDebt && activeTechDebt() !== null; }

    get techDebtSelected(): boolean { return this.techDebtAvailable && appStore.state.techDebtMode; }

    /** A virtual item (vault / tech debt) is selected instead of a branch. */
    get virtualSelected(): boolean { return this.vaultSelected || this.techDebtSelected; }

    /** Name of the overlay shown instead of the branch (delivery short name or change id), or null. */
    get overlayName(): string | null { return appStore.overlay.name; }

    /** Deliveries offered under the current branch (overlays exist for the active branch only). */
    get deliveries() { return appStore.overlay.deliveries; }

    /** Change id of the active overlay when it is one change (shown under its delivery), else "". */
    get activeChangeId(): string { return appStore.overlay.current?.changeId ?? ""; }

    isOverlayActive(sessionId: string, changeId: string = ""): boolean {
        return appStore.overlay.isActive(sessionId, changeId);
    }

    /** Still loading the repository's changes after open: branch switching waits. */
    get isLoadingChanges(): boolean { return !appStore.git.changesKnown; }

    get isBusy(): boolean { return appStore.state.isRepoActionInProgress || this.isLoadingChanges; }

    get isValidContainer(): boolean {
        const c = this.container;
        return c instanceof PhysicalRepositoryStore || c instanceof ManagedRepositorySessionStore;
    }

    get isManaged(): boolean {
        return this.container instanceof ManagedRepositorySessionStore;
    }

    selectOverlay(sessionId: string, changeId: string = "") {
        appStore.state.vaultMode = false;
        appStore.state.techDebtMode = false;
        appStore.overlay.set(sessionId, changeId);
        this.closeDropdown();
    }

    selectBranch(branch: string) {
        this.closeDropdown();
        appStore.state.vaultMode = false;
        appStore.state.techDebtMode = false;
        appStore.overlay.reset();
        if (branch === this.currentBranch) return;
        const c = this.container;
        if (c instanceof ManagedRepositorySessionStore) {
            // Every branch of a managed repo has its own working copy and agent sessions:
            // nothing to stash or overwrite, so switch right away.
            appStore.state.trackRepoAction(() => c.select_branch(branch));
            return;
        }
        this.confirmBranch = branch;
    }

    selectVault() {
        appStore.overlay.reset();
        appStore.state.vaultMode = true;
        appStore.state.techDebtMode = false;
        this.closeDropdown();
    }

    selectTechDebt() {
        appStore.overlay.reset();
        appStore.state.techDebtMode = true;
        appStore.state.vaultMode = false;
        this.closeDropdown();
    }

    get container() {
        return appStore.agent.session.container;
    }

    get currentBranch(): string | undefined {
        const c = this.container;
        if (c instanceof PhysicalRepositoryStore) return c.workspace?.name;
        if (c instanceof ManagedRepositorySessionStore) return c.workspace?.name;
        return undefined;
    }

    // Without a remote there is nothing to be ahead of or behind: the agent still counts.
    get ahead(): number {
        const c = this.container;
        if (c instanceof PhysicalRepositoryStore) return c.workspace?.ahead ?? 0;
        if (c instanceof ManagedRepositorySessionStore) return appStore.repoSettings.lacksRemote ? 0 : c.workspace?.ahead ?? 0;
        return 0;
    }

    get behind(): number {
        const c = this.container;
        if (c instanceof PhysicalRepositoryStore) return c.workspace?.behind ?? 0;
        if (c instanceof ManagedRepositorySessionStore) return appStore.repoSettings.lacksRemote ? 0 : c.workspace?.behind ?? 0;
        return 0;
    }

    get allBranches(): string[] {
        const c = this.container;
        if (c instanceof PhysicalRepositoryStore) return c.branches;
        if (c instanceof ManagedRepositorySessionStore) return c.branches;
        const b = this.currentBranch;
        return b ? [b] : [];
    }

    get filteredBranches(): string[] {
        const q = this.searchText.toLowerCase().trim();
        if (!q) return this.allBranches;
        return this.allBranches.filter(b => b.toLowerCase().includes(q));
    }

    toggleDropdown(top: number, left: number) {
        if (!this.isDropdownOpen && this.isLoadingChanges) return;
        if (this.isDropdownOpen) {
            this.closeDropdown();
        } else {
            this.dropdownTop = top;
            this.dropdownLeft = left;
            this.isDropdownOpen = true;
            // Managed repos list local + remote branches; pick up ones created meanwhile.
            const c = this.container;
            if (c instanceof ManagedRepositorySessionStore) c.refresh_branches().catch(() => {});
        }
    }

    closeDropdown() {
        this.isDropdownOpen = false;
        this.searchText = "";
    }

    closeDialog() {
        this.showDialog = false;
        this.newBranchName = "";
    }

    changeSearchText(v: string) {
        this.searchText = v;
    }

    changeBranchName(v: string) {
        this.newBranchName = v;
    }

    cancelConfirm() {
        this.confirmBranch = null;
    }

    cancelReset() {
        this.resetDialogOpen = false;
    }

    async confirmCheckout() {
        const branch = this.confirmBranch;
        if (!branch) return;
        this.confirmBranch = null;
        const c = this.container;
        if (c instanceof PhysicalRepositoryStore || c instanceof ManagedRepositorySessionStore) {
            await appStore.state.trackRepoAction(() => c.select_branch(branch));
        }
    }

    async confirmCheckoutCurrent() {
        const branch = this.currentBranch;
        if (!branch) return;
        this.confirmBranch = null;
        const c = this.container;
        if (c instanceof PhysicalRepositoryStore || c instanceof ManagedRepositorySessionStore) {
            await appStore.state.trackRepoAction(() => c.select_branch(branch));
        }
    }

    confirmReset() {
        this.resetDialogOpen = false;
        appStore.state.requestRepoAction("reset");
    }

    // Repo actions menu. Refresh/push/pull/reset run in ReviewSectionStore, which owns the
    // error / merge banners; branch actions reuse this component's dropdown and dialog.
    showActionsMenu(x: number, y: number) {
        const items = [
            { title: t("review_action_refresh"), value: "refresh" },
            { title: t("review_action_push"), value: "push" },
            { title: t("review_action_pull"), value: "pull" },
            ...(this.isManaged ? [] : [{ title: t("review_action_reset"), value: "reset" }]),
            { title: t("review_new_branch_dialog_title"), value: "create-branch" },
            ...(this.isManaged ? [{ title: t("repo_settings_menu"), value: "repo-settings" }] : []),
        ];
        this.actionsMenuStore.show(x, y, items, (value: string) => {
            if (value === "push" || value === "pull" || value === "refresh") appStore.state.requestRepoAction(value);
            else if (value === "reset") this.resetDialogOpen = true;
            else if (value === "create-branch") this.openDialog();
            else if (value === "repo-settings") appStore.repoSettings.open();
        });
    }

    openDialog() {
        this.closeDropdown();
        this.showDialog = true;
        this.newBranchName = "";
    }

    async createBranch() {
        const name = this.newBranchName.trim();
        if (!name || this.isCreatingBranch) return;
        this.isCreatingBranch = true;
        try {
            await appStore.state.trackRepoAction(() => appStore.git.createBranch(name));
            this.closeDialog();
        } finally {
            this.isCreatingBranch = false;
        }
    }
}
