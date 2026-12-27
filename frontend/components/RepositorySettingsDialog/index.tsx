import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { sshKeyOptions } from "@/app_store/ssh_key_options";
import { Dialog } from "@/components/toolkit/Dialog";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import "@/components/toolkit/ScrollShade/s.scroll_shade.css";
import "./s.repo_settings.css";

export const RepositorySettingsDialog = observer(function RepositorySettingsDialog() {
    const store = appStore.repoSettings;
    if (!store.isOpen) return null;

    const busy = !!store.pending;
    const blockedReason = store.pending === "check"
        ? t("repo_settings_checking")
        : store.pending === "remove"
            ? t("repo_settings_removing")
            : !store.isConnected
                ? t("repo_settings_not_connected")
                : null;
    const saveReason = blockedReason ?? (store.address.trim() ? null : t("repo_settings_enter_address"));
    const url = store.remoteUrl;

    const keyField = (
        <>
            <div className="repo_settings__title">{t("repo_settings_key")}</div>
            {/* The wrapper keeps the field its own height in the dialog's column. */}
            <div className="repo_settings__key">
                <SelectInput
                    value={store.key}
                    options={sshKeyOptions()}
                    onChange={store.changeKey}
                    isDisabled={!!blockedReason}
                    fitAnchor
                />
            </div>
        </>
    );
    // Errors and reasons share one place of a fixed height: the box is centred, so any growth would move it.
    const status = (place: string, reason: string | null) => (
        <div className={`repo_settings__status scroll_shade ${place}${store.error ? " repo_settings__status--error" : ""}`}>
            {store.error ?? reason}
        </div>
    );

    return (
        <>
            <Dialog title={t("repo_settings_title")} onClose={store.close} topOnPhone>
                {store.editing ? (
                    <>
                        <div className="repo_settings__title">{t("repo_settings_address")}</div>
                        <TextInput
                            autoFocus
                            placeholder="git@host:owner/repo.git"
                            value={store.address}
                            onChange={store.changeAddress}
                            onEnter={store.save}
                            disabled={busy}
                        />
                        {keyField}
                        <div className="repo_settings__actions">
                            {status("repo_settings__status--beside", saveReason)}
                            <Clickable onClick={store.cancelEdit}>
                                <button className="repo_settings__btn" data-dialog-button="cancel" disabled={busy}>
                                    {t("settings_cancel")}
                                </button>
                            </Clickable>
                            <Clickable onClick={store.save}>
                                <button className="repo_settings__btn repo_settings__btn--main" data-dialog-button="main" disabled={!store.canSave}>
                                    {t("repo_settings_save")}
                                </button>
                            </Clickable>
                        </div>
                    </>
                ) : (
                    <>
                        <div className="repo_settings__title">{t("repo_settings_remote")}</div>
                        {url === null ? (
                            <>
                                <div className="repo_settings__hint">{t("repo_settings_no_remote_hint")}</div>
                                <div className="repo_settings__empty">{t("repo_settings_no_remote")}</div>
                                <Clickable onClick={store.edit}>
                                    <button className="repo_settings__btn repo_settings__btn--main repo_settings__btn--add" disabled={busy}>
                                        {t("repo_settings_add_remote")}
                                    </button>
                                </Clickable>
                            </>
                        ) : (
                            <div className="repo_settings__remote">
                                <div className="repo_settings__remote_info">
                                    <div className="repo_settings__remote_name">origin · {t("repo_settings_pull_push")}</div>
                                    <div className="repo_settings__remote_url">{url}</div>
                                </div>
                                <Clickable onClick={store.edit}>
                                    <button className="repo_settings__link" disabled={busy}>{t("repo_settings_change")}</button>
                                </Clickable>
                                <Clickable onClick={store.askRemove}>
                                    <button className="repo_settings__link" disabled={busy}>{t("repo_settings_remove")}</button>
                                </Clickable>
                            </div>
                        )}
                        {keyField}
                        {status("repo_settings__status--below", blockedReason)}
                    </>
                )}
            </Dialog>
            {store.confirmingRemove && url !== null && (
                <ConfirmDialog focusStart="cancel" topOnPhone
                    title={t("repo_settings_remove_title")}
                    message={t("repo_settings_remove_confirm").replace("{url}", () => url)}
                    confirmLabel={t("repo_settings_remove")}
                    danger
                    onConfirm={store.remove}
                    onCancel={store.cancelRemove}
                />
            )}
        </>
    );
});
