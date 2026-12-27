import React from "react";
import { observer } from "mobx-react-lite";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { Dialog } from "@/components/toolkit/Dialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { t } from "@/i18n";
import type { DeploymentSectionStore } from "./store";

// The question before a bootstrap, and the reason when it did not run.
export const BootstrapDialogs = observer(({ store }: { store: DeploymentSectionStore }) => {
    const name = store.bootstrapAsk;
    const typed = name?.trim().toLowerCase() === "prod";
    return (
        <>
            {name !== null && (
                <ConfirmDialog
                    focusStart="cancel"
                    title={t("deploy_bootstrap_title").replace("{name}", name)}
                    message={t("deploy_bootstrap_what").replace("{name}", name)}
                    confirmLabel={t("deploy_bootstrap")}
                    confirmDisabled={typed && store.bootstrapTypedName !== name}
                    danger
                    topOnPhone={typed}
                    onConfirm={() => void store.startBootstrap()}
                    onCancel={() => store.cancelBootstrap()}
                >
                    <p className="deploy_section__bootstrap_warning">{t("deploy_bootstrap_warning")}</p>
                    {typed && (
                        <label className="deploy_section__bootstrap_confirm">
                            {t("deploy_bootstrap_type_name").replace("{name}", name)}
                            <TextInput autoFocus value={store.bootstrapTypedName} onChange={v => store.setBootstrapTypedName(v)} />
                        </label>
                    )}
                </ConfirmDialog>
            )}
            {store.bootstrapError !== null && (
                <Dialog title={t("deploy_bootstrap_refused")} onClose={() => store.dismissBootstrapError()}>
                    <p className="confirm_dialog__message">{store.bootstrapError}</p>
                    <div className="confirm_dialog__actions">
                        <button
                            className="confirm_dialog__btn confirm_dialog__btn--cancel"
                            data-dialog-button="main"
                            onClick={() => store.dismissBootstrapError()}
                        >
                            {t("deploy_bootstrap_close")}
                        </button>
                    </div>
                </Dialog>
            )}
        </>
    );
});
