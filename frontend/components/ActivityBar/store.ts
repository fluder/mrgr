import { reaction, runInAction } from "mobx";

export type SettingsTab = "appearance" | "tabs" | "ssh-keys" | "agents" | "language-servers" | "sandbox" | "notifications" | "teams";
import { initComponentStore, noop } from "@/utils/mobx";
import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";
import { t } from "@/i18n";
import { unsavedGuard } from "@/components/toolkit/UnsavedGuard/store";
import { appStore } from "@/app_store";
import { THEMES, LANGUAGES, Theme, Language } from "@/app_store/settings";
import { CustomTheme, MAX_CUSTOM_THEMES, MAX_THEME_NAME, newCustomThemeId, BUILTIN_THEME_COLORS, isHexColor } from "@/app_store/themes";
import type { Account } from "@/app_store/account";
import { AXIS_LOCK_DEFAULTS, clampMaxOpenTabs, clampUiScale, UI_SCALE_DEFAULT } from "@/app_store/settings";
import { INERTIA_DEFAULTS } from "@/utils/input_manager/InputManager";
import type { Project } from "@/app_store/project";
import type { Section } from "@/app_store/state";


const MOBILE_QUERY = "(max-width: 768px)";
// Same condition as the compact bar in s.activity_bar.css, where the sections can scroll.
const SHORT_LANDSCAPE_QUERY = "(orientation: landscape) and (max-height: 500px)";

const MENU_PROJECT_LIMIT = 5;

// The sections of the website's page: its anchors, named by its headings.
const WEBSITE_SECTIONS = [
    { anchor: "team", title: "website_team" },
    { anchor: "chat", title: "website_chat" },
    { anchor: "board", title: "website_board" },
    { anchor: "review", title: "website_review" },
    { anchor: "code", title: "website_code" },
    { anchor: "deploy", title: "website_deploy" },
    { anchor: "phone", title: "website_phone" },
] as const;

export class ActivityBarStore {
    section: Section = "code";
    onSectionChange: (s: Section) => any = noop;
    isAgentOpen: boolean = false;
    onAgentToggle: () => any = noop;
    isAccountMenuOpen: boolean = false;
    websiteMenu = new ContextMenuStore();
    isSettingsModalOpen: boolean = false;
    settingsTab: SettingsTab = "appearance";
    teamSettingsId: string | null = null;   // Team settings dialog (replaces the Settings dialog while open)
    isSetupAgentModalOpen: boolean = false;
    isMobile: boolean = window.matchMedia(MOBILE_QUERY).matches;
    isShortLandscape: boolean = window.matchMedia(SHORT_LANDSCAPE_QUERY).matches;
    editingThemeId: string | null = null;   // Custom theme open in the Appearance editor
    deletingThemeId: string | null = null;  // Custom theme waiting for the delete confirmation
    invalidThemeColors = new Set<string>(); // "<theme id>:<token>" of colour fields whose text is not a valid colour

    constructor() {
        initComponentStore(this);

        const mq = window.matchMedia(MOBILE_QUERY);
        mq.addEventListener("change", (e) => {
            runInAction(() => { this.isMobile = e.matches; });
        });
        window.matchMedia(SHORT_LANDSCAPE_QUERY).addEventListener("change", (e) => {
            runInAction(() => { this.isShortLandscape = e.matches; });
        });

        reaction(
            () => appStore.state.settingsRequest,
            (req) => { if (req) this.openSettingsModal(req.tab); }
        );
        reaction(
            () => appStore.state.teamSettingsRequest,
            (req) => { if (req) this.openTeamSettings(req.teamId); }
        );
    }

    get account(): Account | null {
        // The server's copy where it has arrived: name and email can be changed outside of the app.
        const account = appStore.account.account;
        return (account && appStore.account.repository.get(account.id)?.value) || account;
    }

    get projects(): Project[] {
        return appStore.project.all;
    }

    // Projects shown in the switch menu: the last used ones, newest first.
    get menuProjects(): Project[] {
        return appStore.project.recentProjects(MENU_PROJECT_LIMIT);
    }

    get selectedProjectId() {
        return appStore.project.selectedProjectId;
    }

    get hasTeam(): boolean {
        return !!appStore.agent.team;
    }

    setSection(section: Section) {
        this.section = section;
        this.onSectionChange(section);
    }

    // Switching tabs or closing the modal drops a tab's unsaved form (e.g. Teams pages): ask first.
    setSettingsTab(tab: SettingsTab) {
        if (tab === this.settingsTab) return;
        unsavedGuard.guardLeave(() => { this.settingsTab = tab; });
    }

    // Setting a colour back to the base value drops the override, so later base changes still show through.
    setThemeColor(id: string, key: string, value: string) {
        if (!isHexColor(value)) return;
        this.updateTheme(id, c => {
            const colors = { ...c.colors };
            if (value.toLowerCase() === BUILTIN_THEME_COLORS[c.base]?.[key]?.toLowerCase()) delete colors[key];
            else colors[key] = value.toLowerCase();
            return { ...c, colors };
        });
    }

    setThemeColorInvalid(field: string, invalid: boolean) {
        if (invalid) this.invalidThemeColors.add(field);
        else this.invalidThemeColors.delete(field);
    }

    toggleAgent() {
        this.onAgentToggle();
    }

    toggleAccountMenu() {
        this.isAccountMenuOpen = !this.isAccountMenuOpen;
    }

    closeAccountMenu() {
        this.isAccountMenuOpen = false;
    }

    // Empty where there is no website service: nothing of it is shown then.
    get websiteSections(): { anchor: string; title: string }[] {
        if (!(window as any).config?.website_enabled) return [];
        return WEBSITE_SECTIONS.map(s => ({ anchor: s.anchor, title: t(s.title) }));
    }

    openWebsiteMenu(x: number, y: number) {
        const options = this.websiteSections.map(s => ({ value: s.anchor, title: s.title }));
        this.websiteMenu.show(x, y, options, anchor => this.openWebsiteSection(anchor));
    }

    openWebsiteSection(anchor: string) {
        this.isAccountMenuOpen = false;
        window.location.assign(`/about#${anchor}`);
    }

    closeProject() {
        appStore.project.closeProject();
        this.isAccountMenuOpen = false;
    }

    closeSetupAgentModal() {
        this.isSetupAgentModalOpen = false;
    }

    closeTeamSettings() {
        this.teamSettingsId = null;
    }

    get unreadNotifications(): number {
        return appStore.notification.newCount;
    }

    openNotifications() {
        this.isAccountMenuOpen = false;
        appStore.notification.openPanel();
    }

    openSetupAgentModal() {
        this.isAccountMenuOpen = false;
        this.isSetupAgentModalOpen = true;
    }

    openSettingsModal(tab: SettingsTab = "appearance") {
        this.isAccountMenuOpen = false;
        this.isSettingsModalOpen = true;
        this.editingThemeId = null;
        this.deletingThemeId = null;
        this.settingsTab = tab;
    }

    openTeamSettings(teamId: string) {
        this.isSettingsModalOpen = false;
        this.teamSettingsId = teamId;
    }

    // The personas link: Settings > Teams on the team's personas / templates pages.
    openTeamPersonas() {
        const id = this.teamSettingsId;
        this.teamSettingsId = null;
        if (id) appStore.state.requestTeamPersonas(id);
    }

    selectProject(id: string) {
        appStore.project.selectProject(id);
        this.isAccountMenuOpen = false;
    }

    get themes(): Theme[] {
        return THEMES;
    }

    get currentTheme(): string {
        return appStore.settings.selectedThemeId;
    }

    get currentLanguage(): string {
        return appStore.settings.currentSettings?.language ?? "en";
    }

    get currentMaxOpenTabsDesktop(): number {
        return clampMaxOpenTabs(appStore.settings.currentSettings?.max_open_tabs_desktop ?? 10);
    }

    get currentMaxOpenTabsMobile(): number {
        return clampMaxOpenTabs(appStore.settings.currentSettings?.max_open_tabs_mobile ?? 2);
    }

    get currentUiScaleDesktop(): number {
        return clampUiScale(appStore.settings.currentSettings?.ui_scale_desktop ?? UI_SCALE_DEFAULT);
    }

    get currentUiScaleMobile(): number {
        return clampUiScale(appStore.settings.currentSettings?.ui_scale_mobile ?? UI_SCALE_DEFAULT);
    }

    get currentAccordionCollapsedBottom(): boolean {
        return appStore.settings.accordionCollapsedBottom;
    }

    get currentEditorStickyScroll(): boolean {
        return appStore.settings.editorStickyScroll;
    }

    get currentEditorHideGuidesAtHighSpeed(): boolean {
        return appStore.settings.editorHideGuidesAtHighSpeed;
    }

    get currentEditorGuidesHideSpeed(): number {
        return appStore.settings.editorGuidesHideSpeed;
    }

    get currentTouchInertia() {
        return appStore.settings.touchInertia;
    }

    get currentTouchAxisLock() {
        return appStore.settings.touchAxisLock;
    }

    get languages(): Language[] {
        return LANGUAGES;
    }

    previewMaxOpenTabsDesktop(n: number) {
        if (Number.isFinite(n)) appStore.settings.testSettings({ max_open_tabs_desktop: clampMaxOpenTabs(n) });
    }

    previewMaxOpenTabsMobile(n: number) {
        if (Number.isFinite(n)) appStore.settings.testSettings({ max_open_tabs_mobile: clampMaxOpenTabs(n) });
    }

    previewUiScaleDesktop(n: number) {
        if (Number.isFinite(n)) appStore.settings.testSettings({ ui_scale_desktop: clampUiScale(n) });
    }

    previewUiScaleMobile(n: number) {
        if (Number.isFinite(n)) appStore.settings.testSettings({ ui_scale_mobile: clampUiScale(n) });
    }

    previewAccordionCollapsedBottom(on: boolean) {
        appStore.settings.testSettings({ mobile_accordion_collapsed_bottom: on });
    }

    previewEditorStickyScroll(on: boolean) {
        appStore.settings.testSettings({ editor_sticky_scroll: on });
    }

    previewEditorHideGuidesAtHighSpeed(on: boolean) {
        appStore.settings.testSettings({ editor_hide_guides_at_high_speed: on });
    }

    previewEditorGuidesHideSpeed(v: number) {
        if (Number.isFinite(v)) appStore.settings.testSettings({ editor_guides_hide_speed: v });
    }

    previewTouchInertia(partial: { touch_inertia_friction?: number; touch_inertia_stop_speed?: number; touch_inertia_window_ms?: number }) {
        if (Object.values(partial).every(v => Number.isFinite(v))) appStore.settings.testSettings(partial);
    }

    previewTouchAxisLock(partial: { touch_axis_lock_px?: number; touch_axis_lock_ratio?: number; touch_axis_escape_px?: number }) {
        if (Object.values(partial).every(v => Number.isFinite(v))) appStore.settings.testSettings(partial);
    }

    previewTheme(themeId: string) {
        if (this.isMobile) {
            appStore.settings.testSettings({ theme_mobile: themeId });
        } else {
            appStore.settings.testSettings({ theme_desktop: themeId });
        }
    }

    previewLanguage(languageId: string) {
        appStore.settings.testSettings({ language: languageId });
    }

    resetTouchInertia() {
        appStore.settings.testSettings({
            touch_inertia_friction: INERTIA_DEFAULTS.friction,
            touch_inertia_stop_speed: INERTIA_DEFAULTS.stopSpeed,
            touch_inertia_window_ms: INERTIA_DEFAULTS.windowMs,
        });
    }

    resetTouchAxisLock() {
        appStore.settings.testSettings({
            touch_axis_lock_px: AXIS_LOCK_DEFAULTS.lockPx,
            touch_axis_lock_ratio: AXIS_LOCK_DEFAULTS.ratio,
            touch_axis_escape_px: AXIS_LOCK_DEFAULTS.escapePx,
        });
    }

    resetThemeColor(id: string, key: string) {
        this.updateTheme(id, c => {
            const colors = { ...c.colors };
            delete colors[key];
            return { ...c, colors };
        });
    }

    // "Settings" in the Team settings breadcrumbs: back to the Teams tab.
    backToSettings() {
        this.teamSettingsId = null;
        this.openSettingsModal("teams");
    }

    get customThemes(): CustomTheme[] {
        return appStore.settings.customThemes;
    }

    get editingTheme(): CustomTheme | null {
        return this.customThemes.find(c => c.id === this.editingThemeId) ?? null;
    }

    get canAddTheme(): boolean {
        return this.customThemes.length < MAX_CUSTOM_THEMES;
    }

    // Save stays disabled while any colour field holds text that is not a valid colour.
    get canSaveSettings(): boolean {
        return this.invalidThemeColors.size === 0;
    }

    // Copy of a built-in theme (or of an own one): same base, same changed colours. The copy becomes selected.
    duplicateTheme(sourceId: string) {
        if (!this.canAddTheme) return;
        const own = this.customThemes.find(c => c.id === sourceId);
        const builtin = THEMES.find(th => th.id === sourceId);
        const name = ((own?.name ?? builtin?.name ?? sourceId) + " copy").slice(0, MAX_THEME_NAME);
        const copy: CustomTheme = { id: newCustomThemeId(), name, base: own?.base ?? sourceId, colors: { ...(own?.colors ?? {}) } };
        this.setCustomThemes([...this.customThemes, copy]);
        this.previewTheme(copy.id);
        this.editingThemeId = copy.id;
    }

    renameTheme(id: string, name: string) {
        this.updateTheme(id, c => ({ ...c, name: name.slice(0, MAX_THEME_NAME) }));
    }

    editTheme(id: string | null) {
        this.editingThemeId = id;
    }

    askDeleteTheme(id: string | null) {
        this.deletingThemeId = id;
    }

    // Deleting a theme that is selected (on either device class) falls back to its base theme.
    deleteTheme(id: string) {
        const theme = this.customThemes.find(c => c.id === id);
        this.deletingThemeId = null;
        if (!theme) return;
        const s = appStore.settings.currentSettings;
        const fallback: Record<string, string> = {};
        if (s?.theme_desktop === id) fallback.theme_desktop = theme.base;
        if (s?.theme_mobile === id) fallback.theme_mobile = theme.base;
        appStore.settings.testSettings({ ...fallback, custom_themes: this.customThemes.filter(c => c.id !== id) });
        if (this.editingThemeId === id) this.editingThemeId = null;
    }

    saveSettings() {
        // Persist the settings draft first: custom themes are then no longer "unsaved", so only OTHER dirty
        // forms (own Save buttons) trigger the question.
        appStore.settings.saveSettings();
        unsavedGuard.guardLeave(() => { this.isSettingsModalOpen = false; });
    }

    cancelSettings() {
        unsavedGuard.guardLeave(() => {
            appStore.settings.revertSettings();
            this.isSettingsModalOpen = false;
        });
    }

    refreshApp() {
        this.isAccountMenuOpen = false;
        appStore.startRefresh();
    }

    signOut() {
        this.isAccountMenuOpen = false;
        appStore.account.signOut();
    }

    // Custom themes change in the settings draft like the other settings: Save keeps them, Cancel drops them.
    private setCustomThemes(list: CustomTheme[]) {
        appStore.settings.testSettings({ custom_themes: list });
    }

    private updateTheme(id: string, change: (c: CustomTheme) => CustomTheme) {
        this.setCustomThemes(this.customThemes.map(c => c.id === id ? change(c) : c));
    }
}
