import React from "react";
import { observer } from "mobx-react-lite";
import { Dialog } from "@/components/toolkit/Dialog";
import { Clickable } from "@/components/toolkit/Clickable";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import "@/components/toolkit/ConfirmDialog/s.confirm_dialog.css";

// Said after a clone that opened work already on the agent. Mounted at the app root:
// the dashboard with the clone form is gone once the project is open.
export const EarlierWorkDialog = observer(function EarlierWorkDialog() {
    const id = appStore.state.earlierWorkProjectId;
    if (!id || id !== appStore.project.selectedProjectId) return null;
    const close = () => appStore.state.setEarlierWorkNotice(null);
    return (
        <Dialog title={appStore.project.all.find(p => p.id === id)?.name ?? ""} onClose={close} focusStart="main">
            <p className="confirm_dialog__message">{t("dashboard_clone_earlier_work")}</p>
            <div className="confirm_dialog__actions">
                <Clickable onClick={close}>
                    <button data-dialog-button="main" className="confirm_dialog__btn confirm_dialog__btn--confirm">{t("file_error_ok")}</button>
                </Clickable>
            </div>
        </Dialog>
    );
});
