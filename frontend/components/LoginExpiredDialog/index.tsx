import React from "react";
import { observer } from "mobx-react-lite";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
// Same layer as the "unsaved changes" question: above any other dialog.
import "@/components/toolkit/UnsavedGuard/s.unsaved_guard.css";

// Asked when the login gets invalid while the page is in use; mounted once at the app root.
export const LoginExpiredDialog = observer(function LoginExpiredDialog() {
    if (!appStore.account.isExpiryAsked) return null;
    return (
        <div className="unsaved_guard">
            <ConfirmDialog focusStart="cancel"
                title={t("login_expired")}
                message={t("login_expired_message")}
                confirmLabel={t("login_expired_confirm")}
                cancelLabel={t("login_expired_stay")}
                onConfirm={() => appStore.account.leaveExpired()}
                onCancel={() => appStore.account.declineExpiry()}
            />
        </div>
    );
});
