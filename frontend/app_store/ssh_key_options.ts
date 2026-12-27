import { appStore } from "@/app_store";
import { t } from "@/i18n";

// SelectInput value of the "manage keys" entry (opens Settings > SSH keys instead of selecting).
export const MANAGE_KEYS = "__manage_keys__";
export const NO_KEY = "";

export function sshKeyOptions(): { title: string; value: string }[] {
    const keys = Object.values(appStore.agent.session?.ssh_keys?.keys ?? {});
    return [
        { title: t("dashboard_clone_key_none"), value: NO_KEY },
        ...keys.map(k => ({ title: k.name.trim() || k.id, value: k.id })),
        { title: t("dashboard_clone_key_manage"), value: MANAGE_KEYS },
    ];
}

// A key removed in settings meanwhile falls back to "no key".
export function listedKey(id: string | null | undefined): string {
    const keys = appStore.agent.session?.ssh_keys?.keys ?? {};
    return id && keys[id] ? id : NO_KEY;
}

// Why a new key can not be added yet; null: it can. The name is optional.
export function addKeyBlock(connected: boolean, privateKey: string): string | null {
    if (!connected) return t("repo_settings_not_connected");
    return privateKey.trim() ? null : t("ssh_keys_add_need_private");
}
