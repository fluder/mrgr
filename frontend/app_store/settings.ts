import { autorun, makeAutoObservable, runInAction } from "mobx";
import { Entity } from "@/app_store/stream/entity";
import { Account, AccountSettings } from "@/app_store/account";
import { resolveTheme, ResolvedTheme, DEFAULT_THEME_ID, CustomTheme } from "@/app_store/themes";
import { INERTIA_DEFAULTS, InertiaParams, setInertiaParams } from "@/utils/input_manager/InputManager";


export interface Theme {
    id: string;
    name: string;
    bg: string;
    accent: string;
}

export interface Language {
    id: string;
    name: string;
    nativeName: string;
}

export const LANGUAGES: Language[] = [
    { id: "en", name: "English",    nativeName: "English" },
    { id: "pl", name: "Polish",     nativeName: "Polski" },
    { id: "ua", name: "Ukrainian",  nativeName: "Українська" },
];

export const THEMES: Theme[] = [
    { id: "darcula",  name: "Darcula",   bg: "#232425", accent: "#2f65ca" },
    { id: "dark",     name: "Dark+",     bg: "#1e1e1e", accent: "#007acc" },
    { id: "monokai",  name: "Monokai",   bg: "#272822", accent: "#a6e22e" },
    { id: "dracula",  name: "Dracula",   bg: "#282a36", accent: "#bd93f9" },
    { id: "phosphor", name: "Phosphor", bg: "#0d1017", accent: "#40b950" },
    { id: "light",    name: "Light+",    bg: "#ffffff", accent: "#005fb8" },
];


// Open editor tabs per device kind; tabs beyond the limit are closed, oldest first.
export const MAX_OPEN_TABS_MIN = 1;
export const MAX_OPEN_TABS_MAX = 50;
export function clampMaxOpenTabs(v: number): number {
    return Math.min(MAX_OPEN_TABS_MAX, Math.max(MAX_OPEN_TABS_MIN, Math.round(v)));
}

// Touch fling tuning ranges (friction per 60 fps frame, stop speed in px per frame, window in ms).
export const INERTIA_RANGES = {
    friction: { min: 0.9, max: 0.99 },
    stopSpeed: { min: 0.1, max: 5 },
    windowMs: { min: 20, max: 300 },
};

// UI scale in percent: 100 is the default size, the slider allows 50-200 in steps of 5.
export const UI_SCALE_MIN = 50;
export const UI_SCALE_MAX = 200;
export const UI_SCALE_STEP = 5;
export const UI_SCALE_DEFAULT = 100;
export function clampUiScale(v: number): number {
    if (typeof v !== "number" || !Number.isFinite(v)) return UI_SCALE_DEFAULT;
    return Math.min(UI_SCALE_MAX, Math.max(UI_SCALE_MIN, Math.round(v)));
}

// Last known UI scale per device class, kept in localStorage so it can be applied before the account
// has loaded (the account stored there is only written at sign-in and goes stale).
const SCALE_KEY = (mobile: boolean) => mobile ? "ui_scale_mobile" : "ui_scale_desktop";
function storedUiScale(mobile: boolean): number {
    return clampUiScale(parseInt(localStorage.getItem(SCALE_KEY(mobile)) ?? "", 10));
}

const MOBILE_QUERY = "(max-width: 768px)";
// The installed app, in its own window.
const STANDALONE_QUERY = "(display-mode: standalone), (display-mode: window-controls-overlay), (display-mode: minimal-ui)";
// Size of the 100% UI scale relative to plain 16px CSS; the phone default is 90% of the desktop one.
const BASE_FACTOR_DESKTOP = 1.1;
const BASE_FACTOR_MOBILE = 0.99;

export class SettingsStore {
    root: any;
    draft: Entity<Account> | null = null;
    isMobile: boolean = window.matchMedia(MOBILE_QUERY).matches;
    // navigator.standalone is how iOS tells it.
    isStandalone: boolean = window.matchMedia(STANDALONE_QUERY).matches || (window.navigator as any).standalone === true;

    constructor(root: any) {
        this.root = root;
        makeAutoObservable(this, { root: false });

        const mq = window.matchMedia(MOBILE_QUERY);
        mq.addEventListener("change", (e) => {
            runInAction(() => { this.isMobile = e.matches; });
        });
        window.matchMedia(STANDALONE_QUERY).addEventListener("change", (e) => {
            // The installed app in full screen matches none of them, and is still installed.
            if (!e.matches && window.matchMedia("(display-mode: fullscreen)").matches) return;
            runInAction(() => { this.isStandalone = e.matches; });
        });

        autorun(() => setInertiaParams(this.touchInertia));

        // fontFactor goes to --ui-scale on <html>; the root font size (and so every rem) is built on it.
        autorun(() => {
            const scale = this.uiScale;
            document.documentElement.style.setProperty("--ui-scale", String(this.fontFactor));
            // Remember only a loaded account's value (a draft preview is stored too; Cancel brings the saved one back).
            if (this.currentSettings) localStorage.setItem(SCALE_KEY(this.isMobile), String(scale));
        });

        // Built-in base via data-theme, a custom theme's changed colours as inline CSS variables on <html>.
        let applied: string[] = [];
        autorun(() => {
            const { base, overrides } = this.resolvedTheme;
            const root = document.documentElement;
            root.setAttribute("data-theme", base);
            applied.forEach(k => { if (!(k in overrides)) root.style.removeProperty("--color-" + k); });
            Object.entries(overrides).forEach(([k, v]) => root.style.setProperty("--color-" + k, v));
            applied = Object.keys(overrides);
        });
    }

    // Id of the theme selected for this device class (built-in or custom).
    get selectedThemeId(): string {
        return (this.isMobile ? this.currentSettings?.theme_mobile : this.currentSettings?.theme_desktop) ?? DEFAULT_THEME_ID;
    }

    // UI scale in percent for this device class (the last remembered value until the account is loaded).
    get uiScale(): number {
        const s = this.currentSettings;
        const v = this.isMobile ? s?.ui_scale_mobile : s?.ui_scale_desktop;
        if (s) return clampUiScale(v ?? UI_SCALE_DEFAULT);
        return storedUiScale(this.isMobile);
    }

    // Factor from a base font size in the account/code to real pixels: the device's default look times the UI scale.
    get fontFactor(): number {
        return (this.isMobile ? BASE_FACTOR_MOBILE : BASE_FACTOR_DESKTOP) * this.uiScale / 100;
    }

    // Base font size (as stored, 100% scale) -> pixels for JS driven sizes (editors, terminal, logs).
    scaleFont(base: number): number {
        return Math.round(base * this.fontFactor);
    }

    // Pixels (after a zoom gesture) -> base font size to store. `prevBase` is the stored value before the gesture:
    // when rounding would hide a one pixel step at a small scale, the base moves by one so zooming never gets stuck.
    unscaleFont(px: number, prevBase: number): number {
        const base = Math.round(px / this.fontFactor);
        if (base === prevBase && px !== this.scaleFont(prevBase)) return prevBase + (px > this.scaleFont(prevBase) ? 1 : -1);
        return base;
    }

    get customThemes(): CustomTheme[] {
        return this.currentSettings?.custom_themes ?? [];
    }

    get resolvedTheme(): ResolvedTheme {
        return resolveTheme(this.selectedThemeId, this.customThemes);
    }

    // Built-in theme the app (and the editor's Monaco scheme) is based on.
    get effectiveBaseTheme(): string {
        return this.resolvedTheme.base;
    }

    get currentSettings(): AccountSettings | null {
        return this.draft?.value.settings ?? this.root.account.settings;
    }

    get accordionCollapsedBottom(): boolean {
        return this.currentSettings?.mobile_accordion_collapsed_bottom ?? true;
    }

    get editorStickyScroll(): boolean {
        return this.currentSettings?.editor_sticky_scroll ?? true;
    }

    // Fling tuning: a finite value is clamped to its range, anything else (missing, NaN) gives the default.
    get touchInertia(): InertiaParams {
        const s = this.currentSettings;
        const pick = (v: number | undefined, key: keyof InertiaParams) => {
            if (typeof v !== "number" || !Number.isFinite(v)) return INERTIA_DEFAULTS[key];
            const r = INERTIA_RANGES[key];
            return Math.min(r.max, Math.max(r.min, v));
        };
        return {
            friction: pick(s?.touch_inertia_friction, "friction"),
            stopSpeed: pick(s?.touch_inertia_stop_speed, "stopSpeed"),
            windowMs: pick(s?.touch_inertia_window_ms, "windowMs"),
        };
    }

    testSettings(partial: Partial<AccountSettings>) {
        const accountId = this.root.account.account?.id;
        const accountEntity: Entity<Account> | null = accountId
            ? this.root.account.repository.get(accountId)
            : null;
        // Keep earlier unsaved previews: several settings can be changed before Save.
        this.draft = this.draft ?? accountEntity?.copy() ?? null;
        if (this.draft) {
            const current = this.draft.value.settings;
            this.draft.update({ settings: { ...current, ...partial } });
        }
    }

    revertSettings() {
        this.draft = null;
    }

    saveSettings() {
        if (this.draft) {
            this.root.account.repository.save(this.draft);
            this.draft = null;
        }
    }
}
