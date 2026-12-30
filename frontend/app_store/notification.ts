import { makeAutoObservable, runInAction } from "mobx";
import { EntityRepository } from "@/app_store/stream/entity_repository";
import { Entity } from "@/app_store/stream/entity";
import { performApiRequest } from "@/utils/api";

export type NotificationCategory = "turn_ended" | "turn_failed" | "handin_ready";
export const NOTIFICATION_CATEGORIES: NotificationCategory[] = ["turn_ended", "turn_failed", "handin_ready"];

export interface AppNotification {
    id: string;
    account_id: string;
    event_id: string;         // the event whose content the row holds (marking read applies to it only)
    category: string;
    project_id: string | null;
    agent_session_id: string | null;
    title: string;
    body: string;
    url: string;
    data: Record<string, any>;
    created_at: number;
    read_at: number | null;   // opened what it's about → no highlight in the list
    seen_at?: number | null;  // opened the list → not counted in the badge
    resolved_at: number | null;
    updated_at: number;
    is_deleted?: boolean;
}

// Stream entity `notification_settings` (owned by the notifications service), one per account:
// id = account_id. One switch overall, per category and per project. Muted notifications still
// land in the timeline (already read), but are not pushed. Categories missing from `categories` are on.
export interface NotificationSettings {
    id: string;
    account_id: string;
    enabled: boolean;
    categories: Record<string, boolean>;
    muted_projects: string[];
    updated_at: number;
    is_deleted?: boolean;
}

export type NotificationPreferences = Pick<NotificationSettings, "enabled" | "categories" | "muted_projects">;

export const DEFAULT_NOTIFICATION_PREFERENCES: NotificationPreferences = { enabled: true, categories: {}, muted_projects: [] };

export type PushState = "unsupported" | "denied" | "off" | "on" | "busy";


function urlBase64ToUint8Array(base64: string): Uint8Array<ArrayBuffer> {
    const padding = "=".repeat((4 - (base64.length % 4)) % 4);
    const raw = atob((base64 + padding).replace(/-/g, "+").replace(/_/g, "/"));
    return Uint8Array.from(raw, c => c.charCodeAt(0));
}

export function parseDeepLink(url: string): { project: string | null; agentSession: string | null; section: string | null } | null {
    try {
        const u = new URL(url, window.location.origin);
        const project = u.searchParams.get("project");
        const agentSession = u.searchParams.get("agent_session");
        const section = u.searchParams.get("section");
        if (!project && !agentSession) return null;
        return { project, agentSession, section };
    } catch {
        return null;
    }
}

export class NotificationStore {
    root: any;
    repository = new EntityRepository<AppNotification>("id");
    settingsRepository = new EntityRepository<NotificationSettings>("id");
    isPanelOpen: boolean = false;
    pushState: PushState = "off";
    pushError: string | null = null;

    constructor(root: any) {
        this.root = root;
        makeAutoObservable(this, { repository: false, settingsRepository: false, root: false });

        this.refreshPushState();
        this._listenServiceWorker();
    }

    // ── Preferences (saved on every change; the service may reject it → reverted, see lastSettingsError) ──

    get preferences(): NotificationPreferences {
        const accountId = this.root.account.account?.id;
        const v = accountId ? this.settingsRepository.get(accountId)?.value : null;
        if (!v) return { ...DEFAULT_NOTIFICATION_PREFERENCES };
        return { enabled: v.enabled ?? true, categories: v.categories ?? {}, muted_projects: v.muted_projects ?? [] };
    }

    updatePreferences(partial: Partial<NotificationPreferences>) {
        const accountId = this.root.account.account?.id;
        if (!accountId) return;
        this.settingsRepository.clearSyncError();
        const existing = this.settingsRepository.get(accountId);
        if (existing) {
            existing.update(partial);
            return;
        }
        const entity = new Entity<NotificationSettings>("id", null, null);
        entity.update({ id: accountId, account_id: accountId, ...this.preferences, ...partial } as NotificationSettings);
        this.settingsRepository.save(entity);
    }

    /** The last change of the preferences the server couldn't apply (it was reverted). */
    get lastSettingsError(): string | null {
        return this.settingsRepository.lastSyncError?.error ?? null;
    }

    get all(): AppNotification[] {
        return this.repository.active
            .map(e => e.value)
            // created_at is the latest event's time; updated_at also moves on read/seen.
            .sort((a, b) => (b.created_at ?? 0) - (a.created_at ?? 0));
    }

    /** Highlighted in the list until the user opens the session / review. */
    get unreadCount(): number {
        return this.all.filter(n => !n.read_at).length;
    }

    /** Badge count: unread and not yet seen in the opened list. */
    get newCount(): number {
        return this.all.filter(n => !n.read_at && !n.seen_at).length;
    }

    // Opening the list (desktop popover or mobile sheet) clears the badge; items stay
    // highlighted until their session / review is opened (or "Mark all as read").
    openPanel() {
        this.isPanelOpen = true;
        if (this.newCount > 0) this.markSeen().catch(() => {});
    }

    open(n: AppNotification) {
        this.closePanel();
        this.markRead(n.id);
        this.openUrl(n.url);
    }

    // Deep link: /?project=<id>&agent_session=<id>[&section=review]
    openUrl(url: string) {
        const link = parseDeepLink(url);
        if (!link) return;
        this.root.state.requestDeepLink(link);
    }
    togglePanel() {
        if (this.isPanelOpen) this.closePanel();
        else this.openPanel();
    }
    closePanel() { this.isPanelOpen = false; }

    /** Marks one notification read through the stream push (the server applies it only while the row still
     *  holds the same event; if it can't, the change is reverted to what the stream shows). */
    markRead(id: string) {
        const entity = this.repository.get(id);
        if (!entity || entity.value.read_at) return;
        entity.update({ read_at: Date.now() / 1000 + this.repository.timeDiff / 1000 });
    }

    async markAllRead() {
        await this._api("read_all/", "POST", {});
    }

    async markSeen() {
        await this._api("seen/", "POST", {});
    }

    // ── Web Push (this device) ───────────────────────────────────────────────

    get pushSupported(): boolean {
        return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
    }

    async _registration(): Promise<ServiceWorkerRegistration> {
        return navigator.serviceWorker.register("/sw.js", { scope: "/" });
    }

    async refreshPushState() {
        if (!this.pushSupported) { runInAction(() => { this.pushState = "unsupported"; }); return; }
        if (Notification.permission === "denied") { runInAction(() => { this.pushState = "denied"; }); return; }
        try {
            const reg = await navigator.serviceWorker.getRegistration("/");
            const sub = reg ? await reg.pushManager.getSubscription() : null;
            runInAction(() => { this.pushState = sub ? "on" : "off"; });
            // Keep the backend in sync (e.g. its row was pruned while this device was offline).
            if (sub && this.root.account.token) {
                await this._api("subscriptions/", "POST", sub.toJSON());
            }
        } catch {
            runInAction(() => { this.pushState = "off"; });
        }
    }

    // Asks the browser for permission only here (user click), never on page load.
    async enablePush() {
        if (!this.pushSupported) return;
        this.pushState = "busy";
        this.pushError = null;
        try {
            const permission = await Notification.requestPermission();
            if (permission !== "granted") {
                runInAction(() => { this.pushState = permission === "denied" ? "denied" : "off"; });
                return;
            }
            const reg = await this._registration();
            await navigator.serviceWorker.ready;
            const { public_key } = await this._api("vapid_key/", "GET");
            let sub = await reg.pushManager.getSubscription();
            if (!sub) {
                sub = await reg.pushManager.subscribe({
                    userVisibleOnly: true,
                    applicationServerKey: urlBase64ToUint8Array(public_key),
                });
            }
            await this._api("subscriptions/", "POST", sub.toJSON());
            runInAction(() => { this.pushState = "on"; });
        } catch (e: any) {
            runInAction(() => { this.pushState = "off"; this.pushError = String(e?.message ?? e); });
        }
    }

    async disablePush() {
        this.pushState = "busy";
        try {
            const reg = await navigator.serviceWorker.getRegistration("/");
            const sub = reg ? await reg.pushManager.getSubscription() : null;
            if (sub) {
                await this._api("subscriptions/delete/", "POST", { endpoint: sub.endpoint }).catch(() => {});
                await sub.unsubscribe();
            }
        } finally {
            runInAction(() => { this.pushState = "off"; });
        }
    }

    async sendTest(): Promise<number> {
        const res = await this._api("test/", "POST", {});
        return res.sent ?? 0;
    }

    private _headers() {
        return { Authorization: `Bearer ${this.root.account.token}` };
    }

    private _api(path: string, method: string, body?: any) {
        return performApiRequest(`${this.root.apiUrl}/api/notifications/${path}`, method, body, this._headers());
    }

    private _listenServiceWorker() {
        if (!("serviceWorker" in navigator)) return;
        navigator.serviceWorker.startMessages?.();
        navigator.serviceWorker.addEventListener("message", (event: MessageEvent) => {
            const msg = event.data;
            // Held as long as the tab is the app: tells the service worker that it takes notification clicks.
            if (msg?.type === "app_tab_id") {
                navigator.locks?.request(`mrgr-app:${msg.id}`, { mode: "shared" }, () => new Promise(() => {}));
            }
            if (msg?.type === "notification_click" && msg.url) {
                if (msg.id) this.markRead(msg.id);
                this.openUrl(msg.url);
            }
        });
        // Once there is a worker, and again when a newer one takes over.
        const announce = () => navigator.serviceWorker.ready.then(reg => reg.active?.postMessage({ type: "app_tab" }));
        navigator.serviceWorker.addEventListener("controllerchange", announce);
        announce();
    }
}
