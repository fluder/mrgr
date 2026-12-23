import { reaction, runInAction } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { v4 as uuidv4 } from "uuid";
import { DeploymentServiceStore } from "@/app_store/agent/DeploymentService.generated";
import { BrowserSessionStore } from "@/app_store/agent/BrowserSession.generated";
import { TerminalSessionStore } from "@/app_store/agent/TerminalSession.generated";
import { DeploymentProcessStore } from "@/app_store/agent/DeploymentProcess.generated";
import { AgentSessionStore } from "@/app_store/agent/AgentSession.generated";
import { TOUCH_MEDIA_QUERY, isTouchDevice } from "@/utils/device";
import type { AndroidSession } from "./android";

export type { DeploymentServiceStore as DeploymentService };
export type { BrowserSessionStore as BrowserSession };
export type { TerminalSessionStore as TerminalSession };

export function agentSessionLabel(s: AgentSessionStore): string {
    const first = s.first_prompt?.trim();
    const base = s.name || (first ? (first.length > 40 ? first.slice(0, 40) + "…" : first) : "session");
    return `${base} · ${s.id.slice(0, 8)}`;
}

export interface LogTab {
    id: string;
    label: string;
    type: "deploy" | "logs";
}

export type SubTab = "services" | "browser" | "android" | "terminal";

const LANDSCAPE_QUERY = "(min-aspect-ratio: 1)";

// Chip label of a browser: its name, else the host of the current page (never the session id).
function browserChipLabel(s: { id: string; name: string | null; current_url: string | null }): string {
    if (s.name && s.name !== s.id) return s.name;
    if (s.current_url) {
        try { return new URL(s.current_url).host || s.current_url; } catch { return s.current_url; }
    }
    return "browser";
}

export class DeploymentSectionStore {
    activeEnv: string = "";
    customService: string = "";
    proxyTarget: string = "http://localhost:8085";
    isMobile: boolean = isTouchDevice();
    isLandscape: boolean = window.matchMedia(LANDSCAPE_QUERY).matches;
    activeBrowserTabId: string | null = null;
    initializingBrowserTabIds: string[] = [];
    activeAndroidTabId: string | null = null;
    initializingAndroidTabIds: string[] = [];
    // An agent's emulator asked to be stopped: confirm first.
    confirmStopAndroidId: string | null = null;
    activeTerminalTabId: string | null = null;
    newTerminalSessionIds: Set<string> = new Set();
    searchQuery: string = "";
    logTabs: LogTab[] = [];
    activeLogTabId: string | null = null;
    wordWrap: boolean = false;
    logActionCount: number = 0;
    _localLogFontSize: number | null = null;
    activeSubTab: SubTab = "services";
    // A refresh requested from the UI is in flight.
    isRefreshRequested: boolean = false;
    // Not observable: ids of processes whose tab was already shown (see constructor)
    _seenProcessIds: Set<string> = new Set();
    // Not observable — disposer of the process-tab reaction
    _processTabsDisposer: (() => void) | null = null;

    constructor() {
        initComponentStore(this, { _seenProcessIds: false, _processTabsDisposer: false });
        window.matchMedia(TOUCH_MEDIA_QUERY).addEventListener("change", (e) => {
            runInAction(() => { this.isMobile = e.matches; });
        });
        window.matchMedia(LANDSCAPE_QUERY).addEventListener("change", (e) => {
            runInAction(() => { this.isLandscape = e.matches; });
        });
        // A tab for every running process, whoever started it: the UI (which opens its tab
        // itself before the RPC), an agent via `mrgr deployment ...`, or one already running
        // when the section opens. Each process id is handled once, so a tab the user closed
        // isn't reopened.
        this._processTabsDisposer = reaction(
            () => this.processes.filter(p => !p.is_finished).map(p => ({ id: p.id, name: p.name })),
            (running) => {
                for (const p of running) {
                    if (this._seenProcessIds.has(p.id)) continue;
                    this._seenProcessIds.add(p.id);
                    this._showProcessTab(p.name);
                }
            },
            { fireImmediately: true }
        );
        // Restore saved env from project, falling back to the first available environment.
        // A stale env (another project's, or one that was removed) is replaced too.
        reaction(
            () => ({ envs: this.envs, saved: appStore.project.selectedProject?.deployment_env }),
            ({ envs, saved }) => {
                if (this.activeEnv && envs.includes(this.activeEnv)) return;
                const restored = saved && envs.includes(saved) ? saved : envs[0];
                this.activeEnv = restored ?? "";
            },
            { fireImmediately: true }
        );
        // The shown terminal / browser / service becomes the agent context; closed ones leave it.
        reaction(
            () => this.activeContextItems,
            (items, prev) => {
                // Only the kind whose item changed is published: a single chip follows the latest change.
                const state = appStore.state;
                const changed = <T,>(a: T | null, b: T | null | undefined) => JSON.stringify(a) !== JSON.stringify(b ?? null);
                if (items.terminal && changed(items.terminal, prev?.terminal)) state.setActiveContext("terminal", items.terminal);
                if (items.browser && changed(items.browser, prev?.browser)) state.setActiveContext("browser", items.browser);
                if (items.service && changed(items.service, prev?.service)) state.setActiveContext("service", items.service);
            },
            { equals: (a, b) => JSON.stringify(a) === JSON.stringify(b), fireImmediately: true }
        );
        reaction(
            () => ({ t: this.terminalSessions.map(s => s.id), b: this.browserSessions.map(s => s.id) }),
            ({ t, b }) => {
                appStore.state.pruneContext("terminal", r => t.includes(r.id));
                appStore.state.pruneContext("browser", r => b.includes(r.id));
            },
            { equals: (a, c) => JSON.stringify(a) === JSON.stringify(c) }
        );
        // Keep activeBrowserTabId pointing at a valid tab (real or initializing)
        reaction(
            () => this.allBrowserTabs.map(t => t.id),
            (ids) => {
                if (this.activeBrowserTabId && !ids.includes(this.activeBrowserTabId)) {
                    this.activeBrowserTabId = ids[ids.length - 1] ?? null;
                }
            }
        );
        // Keep activeTerminalTabId pointing at a valid session
        reaction(
            () => this.terminalSessions.map(s => s.id),
            (ids) => {
                if (this.activeTerminalTabId && !ids.includes(this.activeTerminalTabId)) {
                    this.activeTerminalTabId = ids[0] ?? null;
                }
            }
        );
    }

    // The terminal / browser / service this section shows now (null: another section or tab), for the
    // agent context to follow.
    get activeContextItems(): { terminal: { id: string; label: string } | null; browser: { id: string; label: string } | null; service: { id: string; env: string; label: string } | null } {
        const none = { terminal: null, browser: null, service: null };
        if (appStore.state.currentSection !== "deploy") return none;
        if (this.activeSubTab === "terminal") {
            const list = this.terminalSessions;
            const s = list.find(x => x.id === this.activeTerminalTabId) ?? list[0];
            return { ...none, terminal: s ? { id: s.id, label: s.name || s.id } : null };
        }
        if (this.activeSubTab === "browser") {
            const real = this.browserSessions;
            const s = real.find(x => x.id === this.activeBrowserTabId) ?? real[real.length - 1];
            return { ...none, browser: s ? { id: s.id, label: browserChipLabel(s) } : null };
        }
        if (this.activeSubTab === "services") {
            const tab = this.logTabs.find(x => x.id === this.activeLogTabId);
            const svc = tab && tab.type === "logs" ? this.services.find(x => x.name === tab.label) : undefined;
            return { ...none, service: svc ? { id: svc.name, env: this.activeEnv, label: `${svc.name} (${this.activeEnv})` } : null };
        }
        return none;
    }

    get activeEnvData() {
        return this.envList.find(e => e.name === this.activeEnv) ?? null;
    }

    get activeEnvError(): string | null {
        return this.envList.find(e => e.name === this.activeEnv)?.short_error ?? null;
    }

    get activeEnvErrorDetail(): string | null {
        return this.envList.find(e => e.name === this.activeEnv)?.error ?? null;
    }

    get activeAndroidTab(): string | null {
        const tabs = this.allAndroidTabs;
        if (this.activeAndroidTabId && tabs.some(t => t.id === this.activeAndroidTabId)) return this.activeAndroidTabId;
        return tabs[tabs.length - 1]?.id ?? null;
    }

    get activeLogProcess() {
        const tab = this.logTabs.find(t => t.id === this.activeLogTabId);
        if (!tab) return null;
        return this.processes.find(p => p.name === tab.label) ?? null;
    }

    get deploymentContext() {
        return appStore.agent.session.project?.deployment ?? null;
    }

    get envList() {
        return Object.values(this.deploymentContext?.envs ?? {});
    }

    get envs(): string[] {
        return this.envList.map(e => e.name);
    }

    get services(): DeploymentServiceStore[] {
        return this.envList.find(e => e.name === this.activeEnv)?.services ?? [];
    }

    get isRefreshingServices(): boolean {
        return this.isRefreshRequested || !!this.activeEnvData?.is_refreshing;
    }

    get isDeploying(): boolean {
        return this.processes.some(p => !p.is_finished);
    }

    get filteredServices(): DeploymentServiceStore[] {
        const q = this.searchQuery.toLowerCase().trim();
        const list = q ? this.services.filter(s => s.name.toLowerCase().includes(q)) : this.services;
        return [...list].sort((a, b) => a.name.localeCompare(b.name));
    }

    get browserSessions(): BrowserSessionStore[] {
        return Object.values(this.deploymentContext?.browser_sessions ?? {});
    }

    get allBrowserTabs(): Array<{ id: string; session: BrowserSessionStore | null }> {
        const sessionIds = new Set(this.browserSessions.map(s => s.id));
        const initializing = this.initializingBrowserTabIds
            .filter(id => !sessionIds.has(id))
            .map(id => ({ id, session: null as BrowserSessionStore | null }));
        return [...this.browserSessions.map(s => ({ id: s.id, session: s })), ...initializing];
    }

    get allAndroidTabs(): Array<{ id: string; session: AndroidSession | null }> {
        const sessionIds = new Set(this.androidSessions.map(s => s.id));
        const initializing = this.initializingAndroidTabIds
            .filter(id => !sessionIds.has(id))
            .map(id => ({ id, session: null as AndroidSession | null }));
        return [...this.androidSessions.map(s => ({ id: s.id, session: s })), ...initializing];
    }

    // Emulators of the project (the user's and agents'), plus tabs still starting.
    get androidSessions(): AndroidSession[] {
        return Object.values(this.deploymentContext?.android_sessions ?? {});
    }

    get terminalSessions(): TerminalSessionStore[] {
        return Object.values(this.deploymentContext?.terminal_sessions ?? {});
    }

    get processes(): DeploymentProcessStore[] {
        return Object.values(this.deploymentContext?.processes.processes ?? {});
    }

    get deployLogs(): string[] {
        return this.activeLogProcess?.output_lines ?? [];
    }

    // Absolute index of deployLogs[0] after the backend scrollback has evicted
    // older lines -- gives each line a stable key across eviction.
    get deployLogBaseIndex(): number {
        return this.activeLogProcess?.output_base_index ?? 0;
    }

    deployService(service: DeploymentServiceStore) {
        const target = `${service.name} @ ${this.activeEnv}`;
        this.openLogTab(`deploy-${target}`, `Deploy: ${target}`, "deploy");
        this.logActionCount++;
        return service.deploy();
    }

    async refreshServices() {
        const env = this.activeEnvData;
        if (!env || this.isRefreshingServices) return;
        runInAction(() => { this.isRefreshRequested = true; });
        try {
            await env.refresh_services();
        } finally {
            runInAction(() => { this.isRefreshRequested = false; });
        }
    }

    setActiveEnv(env: string) {
        this.activeEnv = env;
        appStore.project.setDeploymentEnv(env);
    }
    setSearchQuery(value: string) { this.searchQuery = value; }
    setCustomService(value: string) { this.customService = value; }
    setProxyTarget(value: string) { this.proxyTarget = value; }
    setActiveSubTab(tab: SubTab) { this.activeSubTab = tab; }
    setWordWrap(v: boolean) { this.wordWrap = v; }

    setLogFontSize(pixels: number) {
        const size = appStore.settings.unscaleFont(pixels, this.logBaseFontSize);
        this._localLogFontSize = size;
        appStore.project.setDeployOutputScale(size, this.isMobile);
    }

    setActiveBrowserTab(id: string | null) { this.activeBrowserTabId = id; }

    setActiveAndroidTab(id: string | null) { this.activeAndroidTabId = id; }

    setActiveTerminalTab(id: string | null) { this.activeTerminalTabId = id; }

    selectLogTab(id: string) { this.activeLogTabId = id; }

    openLogTab(id: string, label: string, type: "deploy" | "logs") {
        if (!this.logTabs.some(t => t.id === id)) {
            this.logTabs.push({ id, label, type });
        }
        this.activeLogTabId = id;
    }

    // Browser sessions

    async openBrowserSession() {
        await this.deploymentContext?.create_browser_session(this.proxyTarget);
    }

    async openInlineBrowserTab() {
        const id = uuidv4();
        runInAction(() => {
            this.initializingBrowserTabIds.push(id);
            this.activeBrowserTabId = id;
        });

        const result = await this.deploymentContext?.create_browser_session("about:newtab", id);

        runInAction(() => {
            const idx = this.initializingBrowserTabIds.indexOf(id);
            if (idx < 0) {
                // Tab was closed while RPC was in flight — destroy the session that was created
                if (result) void this.deploymentContext?.destroy_browser_session(id);
                return;
            }
            this.initializingBrowserTabIds.splice(idx, 1);
        });
    }

    async openNewInlineTerminal(serviceName?: string | null, envName?: string | null, agentSessionId?: string | null) {
        await this.deploymentContext?.create_terminal_session(serviceName ?? null, envName ?? null, agentSessionId ?? null);
        const sessions = this.terminalSessions;
        if (sessions.length > 0) {
            const id = sessions[sessions.length - 1].id;
            this.newTerminalSessionIds.add(id);
            this.activeTerminalTabId = id;
        }
    }

    async openServiceTerminal(service: DeploymentServiceStore) {
        await this.openNewInlineTerminal(service.name, this.activeEnv);
        this.activeSubTab = "terminal";
    }

    // p.name is "Deploy: svc @ env", "Deploy: svc @ env (worktree abcd1234)" or "Logs: svc @ env": same id scheme
    // as deployService/showServiceLogs. Focus moves only when no tab is active, so a process an
    // agent starts doesn't pull the user away from the log they are reading.
    _showProcessTab(name: string) {
        const deployMatch = name.match(/^Deploy: (.+)$/);
        const logsMatch = name.match(/^Logs: (.+)$/);
        const id = deployMatch ? `deploy-${deployMatch[1]}` : logsMatch ? `logs-${logsMatch[1]}` : null;
        if (id === null) return;
        if (!this.logTabs.some(t => t.id === id)) {
            this.logTabs.push({ id, label: name, type: deployMatch ? "deploy" : "logs" });
        }
        if (this.activeLogTabId === null) this.activeLogTabId = id;
    }

    showServiceLogs(service: DeploymentServiceStore) {
        const target = `${service.name} @ ${this.activeEnv}`;
        this.openLogTab(`logs-${target}`, `Logs: ${target}`, "logs");
        this.logActionCount++;
        return service.logs();
    }

    closeLogTab(id: string) {
        const tab = this.logTabs.find(t => t.id === id);
        // Optimistically remove tab before RPC round-trip
        const idx = this.logTabs.findIndex(t => t.id === id);
        this.logTabs = this.logTabs.filter(t => t.id !== id);
        if (this.activeLogTabId === id) {
            const next = this.logTabs[idx] ?? this.logTabs[idx - 1] ?? null;
            this.activeLogTabId = next?.id ?? null;
        }
        if (tab) {
            const process = this.processes.find(p => p.name === tab.label);
            if (process) void process.stop();
        }
    }

    async closeTerminalSession(id: string) {
        this.newTerminalSessionIds.delete(id);
        await this.deploymentContext?.destroy_terminal_session(id);
    }

    // Size in pixels: the stored size times the UI scale.
    get logFontSize(): number {
        return appStore.settings.scaleFont(this.logBaseFontSize);
    }

    // Stored size at 100% scale.
    get logBaseFontSize(): number {
        if (this._localLogFontSize !== null) return this._localLogFontSize;
        // Per-project scale wins; 0/undefined means never zoomed, so fall back to the
        // account-wide default so the user's preferred size still applies to new projects.
        const project = appStore.project.selectedProject;
        const saved = this.isMobile ? project?.deploy_output_scale_mobile : project?.deploy_output_scale;
        if (saved) return saved;
        const settings = appStore.account.settings;
        return (this.isMobile ? settings?.deploy_log_font_size_mobile : settings?.deploy_log_font_size_desktop) ?? 11;
    }

    async removeBrowserSession(id: string) {
        const initIdx = this.initializingBrowserTabIds.indexOf(id);
        if (initIdx >= 0) {
            // Still initializing — remove ghost tab; openInlineBrowserTab will destroy on return
            this.initializingBrowserTabIds.splice(initIdx, 1);
            if (this.activeBrowserTabId === id) {
                const tabs = this.allBrowserTabs.filter(t => t.id !== id);
                this.activeBrowserTabId = tabs.length > 0 ? tabs[tabs.length - 1].id : null;
            }
            return;
        }
        await this.deploymentContext?.destroy_browser_session(id);
    }

    // Android emulators

    async startAndroidSession() {
        const id = uuidv4();
        runInAction(() => {
            this.initializingAndroidTabIds.push(id);
            this.activeAndroidTabId = id;
        });
        let result: unknown = null;
        try {
            result = await this.deploymentContext?.create_android_session(null, id);
        } finally {
            runInAction(() => {
                const idx = this.initializingAndroidTabIds.indexOf(id);
                if (idx < 0) {
                    // Closed while starting: stop the emulator that was created
                    if (result) void this.deploymentContext?.destroy_android_session(id);
                    return;
                }
                this.initializingAndroidTabIds.splice(idx, 1);
            });
        }
    }

    // An agent's emulator is in use by the agent: ask before stopping it.
    requestStopAndroid(id: string) {
        const session = this.androidSessions.find(s => s.id === id);
        if (session?.agent_session_id) this.confirmStopAndroidId = id;
        else void this.stopAndroidSession(id);
    }

    cancelStopAndroid() { this.confirmStopAndroidId = null; }

    async stopAndroidSession(id: string) {
        this.confirmStopAndroidId = null;
        const initIdx = this.initializingAndroidTabIds.indexOf(id);
        if (initIdx >= 0) {
            // Still starting: drop the tab; startAndroidSession stops it on return
            this.initializingAndroidTabIds.splice(initIdx, 1);
            return;
        }
        await this.deploymentContext?.destroy_android_session(id);
    }

    // Terminal sessions

    // Agent sessions of the project whose jail can be entered (an agent was picked for them).
    get agentSessions(): AgentSessionStore[] {
        return (appStore.agent.session.project?.agent_sessions ?? []).filter(s => !!s.tab_settings?.backend);
    }

    dispose() {
        this._processTabsDisposer?.();
    }
}
