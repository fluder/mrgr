import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { NOTIFICATION_CATEGORIES, NotificationPreferences } from "@/app_store/notification";
import { Clickable } from "@/components/toolkit/Clickable";
import { t, TranslationKey } from "@/i18n";
import { projectSubtitle } from "@/utils/project_subtitle";

// Saved immediately on every change (own stream entity `notification_settings`, not part of the
// account settings draft). If the notifications service can't apply it, the change is reverted.
function current(): NotificationPreferences {
    return appStore.notification.preferences;
}

function update(partial: Partial<NotificationPreferences>) {
    appStore.notification.updatePreferences(partial);
}

function setCategory(category: string, value: boolean) {
    const s = current();
    update({ categories: { ...s.categories, [category]: value } });
}

function toggleMuted(projectId: string) {
    const muted = current().muted_projects;
    update({ muted_projects: muted.includes(projectId) ? muted.filter(id => id !== projectId) : [...muted, projectId] });
}

export const NotificationsSettings = observer(() => {
    const s = current();
    const store = appStore.notification;
    const [testResult, setTestResult] = React.useState<string | null>(null);
    const pushLabel: Record<string, TranslationKey> = {
        unsupported: "notifications_push_unsupported",
        denied: "notifications_push_denied",
        off: "notifications_push_off",
        on: "notifications_push_on",
        busy: "notifications_push_busy",
    };
    return <>
        <div className="activity_bar__settings_section">
            <div className="activity_bar__settings_section_title">{t("notifications_this_device")}</div>
            <div className="notifications_settings__device">
                <span className="notifications_settings__status">{t(pushLabel[store.pushState])}</span>
                {store.pushState === "off" && (
                    <Clickable onClick={() => store.enablePush()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create">{t("notifications_enable_device")}</button>
                    </Clickable>
                )}
                {store.pushState === "on" && <>
                    <Clickable onClick={async () => {
                        setTestResult(null);
                        try { setTestResult(`${t("notifications_test_sent")}: ${await store.sendTest()}`); }
                        catch (e: any) { setTestResult(String(e?.message ?? e)); }
                    }}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("notifications_send_test")}</button>
                    </Clickable>
                    <Clickable onClick={() => store.disablePush()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("notifications_disable_device")}</button>
                    </Clickable>
                </>}
            </div>
            {store.pushError && <div className="notifications_settings__error">{store.pushError}</div>}
            {testResult && <div className="notifications_settings__hint">{testResult}</div>}
        </div>
        <div className="activity_bar__settings_section">
            <div className="activity_bar__settings_section_title">{t("notifications_categories")}</div>
            <label className="notifications_settings__project notifications_settings__master">
                <input type="checkbox" data-testid="notifications-enabled" checked={s.enabled} onChange={e => update({ enabled: e.target.checked })} />
                <span>{t("notifications_enabled")}</span>
            </label>
            {NOTIFICATION_CATEGORIES.map(c => (
                <label key={c} className="notifications_settings__project" data-category={c}>
                    <input type="checkbox" disabled={!s.enabled} checked={s.categories[c] ?? true} onChange={e => setCategory(c, e.target.checked)} />
                    <span>{t(`notifications_category_${c}` as TranslationKey)}</span>
                </label>
            ))}
            <div className="notifications_settings__hint">{t("notifications_muted_hint")}</div>
            {store.lastSettingsError && (
                <div className="notifications_settings__error" data-testid="notifications-settings-error">
                    {t("notifications_settings_not_saved")}
                </div>
            )}
        </div>
        <div className="activity_bar__settings_section">
            <div className="activity_bar__settings_section_title">{t("notifications_muted_projects")}</div>
            {appStore.project.all.length === 0 && <div className="notifications_settings__hint">{t("account_no_projects")}</div>}
            {appStore.project.all.map(p => (
                <label key={p.id} className="notifications_settings__project">
                    <input type="checkbox" checked={s.muted_projects.includes(p.id)} onChange={() => toggleMuted(p.id)} />
                    <span>{p.name}</span>
                    <span className="notifications_settings__hint">{projectSubtitle(p)}</span>
                </label>
            ))}
        </div>
    </>;
});
