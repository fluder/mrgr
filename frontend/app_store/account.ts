import { makeAutoObservable } from "mobx";
import { performApiRequest } from "@/utils/api";
import { CustomTheme } from "@/app_store/themes";
import { EntityRepository } from "@/app_store/stream/entity_repository";


export type SizesKey = "ui_split_sizes" | "ui_agent_sizes";

export interface AccountSettings {
    ui_split_sizes: number[];
    ui_agent_sizes: number[];
    ui_agent_open: boolean;
    theme_desktop: string;
    theme_mobile: string;
    language: string;
    max_open_tabs_desktop: number;
    max_open_tabs_mobile: number;
    editor_font_size_desktop: number;
    editor_font_size_mobile: number;
    // UI scale in percent (50-200) per device class. Missing = 100.
    ui_scale_desktop?: number;
    ui_scale_mobile?: number;
    deploy_log_font_size_desktop: number;
    deploy_log_font_size_mobile: number;
    // Mobile portrait: collapsed accordion tab sits at the bottom (Code, Review, Deploy).
    mobile_accordion_collapsed_bottom: boolean;
    // Editor on touch devices: hide indent guides only while scrolling fast (false = guides always visible). Missing = true.
    editor_hide_guides_at_high_speed?: boolean;
    editor_sticky_scroll?: boolean;
    // Touch scroll speed (px/ms) above which guides are hidden. Missing = 2.0.
    editor_guides_hide_speed?: number;
    // Touch fling tuning (friction per 60 fps frame, stop speed in px per frame, release-speed window in ms). Missing = built-in defaults.
    touch_inertia_friction?: number;
    touch_inertia_stop_speed?: number;
    touch_inertia_window_ms?: number;
    // Editor touch scroll axis lock (px before locking, dominant/other ratio, px to break the lock). Missing = built-in defaults.
    touch_axis_lock_px?: number;
    touch_axis_lock_ratio?: number;
    touch_axis_escape_px?: number;
    // Last backend/model/effort picked in any agent tab; new sessions start with them.
    agent_last_backend: string;
    agent_last_model: string;
    agent_last_effort: string;
    // Agent pane team list (open / width in px) and Review submit mode; may be missing in older records.
    ui_team_list_open?: boolean;
    ui_team_list_width?: number;
    review_submit_mode?: "uncommitted" | "commits";
    // User themes (built-in base + changed colours); theme_desktop / theme_mobile may hold a custom id. May be missing in older records.
    custom_themes?: CustomTheme[];
}

export interface Account {
    id: string;
    email: string;
    full_name: string;
    settings: AccountSettings;
    updated_at: number; // float Unix timestamp
}


export class AccountStore {
    root: any;
    token: string | null = null;
    account: Account | null = null;
    repository = new EntityRepository<Account>("id");

    constructor(root: any) {
        this.root = root;
        makeAutoObservable(this, { repository: false });

        setTimeout(() => {
            const token = localStorage.getItem("token");
            const accountRaw = localStorage.getItem("account");
            if (token && accountRaw) {
                try {
                    this.account = JSON.parse(accountRaw);
                    this.setToken(token);
                } catch {
                    localStorage.removeItem("token");
                    localStorage.removeItem("account");
                }
            }
        }, 0);
    }

    get isAuthenticated() {
        return this.token !== null && this.account !== null;
    }

    get settings(): AccountSettings | null {
        const entity = this.account ? this.repository.get(this.account.id) : null;
        return entity?.value.settings ?? null;
    }

    // Split sizes while a divider is dragged: shared by every reader of the key (Code and Review use the same
    // one), kept out of the account settings so a drag tick does not touch them. Saved on drag end.
    sizesDraft: Partial<Record<SizesKey, number[]>> = {};

    sizes(key: SizesKey): number[] | undefined {
        return this.sizesDraft[key] ?? this.settings?.[key];
    }

    setSizesDraft(key: SizesKey, sizes: number[]) {
        this.sizesDraft = { ...this.sizesDraft, [key]: sizes };
    }

    setToken(token: string | null) {
        if (token !== this.token) {
            if (this.token) {
                this.root.closeStream();
            }
            this.token = token;
            if (token) {
                this.root.openStream();
            }
        }
    }

    commitSizesDraft(key: SizesKey) {
        const sizes = this.sizesDraft[key];
        if (!sizes) return;
        const { [key]: _, ...rest } = this.sizesDraft;
        this.sizesDraft = rest;
        this.saveSettings({ [key]: [...sizes] });
    }

    saveSettings(partial: Partial<AccountSettings>) {
        if (!this.account) return;
        const entity = this.repository.get(this.account.id);
        if (!entity) return;
        const current = entity.value.settings || { ui_split_sizes: [], ui_agent_sizes: [] };
        entity.update({ settings: { ...current, ...partial } });
    }

    async signIn(email: string, password: string): Promise<void> {
        await this._authRequest("account/sign-in/", { email, password });
    }

    async signUp(email: string, password: string, fullName: string): Promise<void> {
        await this._authRequest("account/register/", { email, password, full_name: fullName });
    }

    signOut() {
        this.account = null;
        localStorage.removeItem("token");
        localStorage.removeItem("account");
        this.setToken(null);
    }

    private async _authRequest(endpoint: string, body: object): Promise<void> {
        const data = await performApiRequest(
            `${this.root.apiUrl}/api/${endpoint}`,
            "POST",
            body
        );
        this.account = { id: data.id, email: data.email, full_name: data.full_name, settings: data.settings || { ui_split_sizes: [], ui_agent_sizes: [], ui_agent_open: false, theme_desktop: "darcula", theme_mobile: "darcula", language: "en", max_open_tabs_desktop: 10, max_open_tabs_mobile: 2, editor_font_size_desktop: 13, editor_font_size_mobile: 13, deploy_log_font_size_desktop: 13, deploy_log_font_size_mobile: 13, mobile_accordion_collapsed_bottom: true, agent_last_backend: "", agent_last_model: "", agent_last_effort: "" }, updated_at: data.updated_at };
        localStorage.setItem("token", data.token);
        localStorage.setItem("account", JSON.stringify(this.account));
        this.setToken(data.token);
    }
}
