import React from "react";
import { observer } from "mobx-react-lite";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { t } from "@/i18n";
import { unsavedGuard } from "./store";
import "./s.unsaved_guard.css";

export { unsavedGuard };

// Marks the calling form as having unsaved edits while `dirty` is true (dirty = values differ from
// the saved ones, so saving or reverting clears it). Unmounting clears it too.
export function useUnsavedChanges(dirty: boolean) {
    const [formId] = React.useState(() => unsavedGuard.newFormId());
    React.useEffect(() => {
        unsavedGuard.setDirty(formId, dirty);
    }, [formId, dirty]);
    React.useEffect(() => () => unsavedGuard.setDirty(formId, false), [formId]);
}

// Same, for forms whose dirty state is derived from store data: `check` is evaluated when the guard is
// asked, so it never lags behind a render (e.g. right after the data was saved).
export function useUnsavedCheck(check: () => boolean) {
    const [formId] = React.useState(() => unsavedGuard.newFormId());
    const ref = React.useRef(check);
    ref.current = check;
    React.useEffect(() => {
        unsavedGuard.setDirtyCheck(formId, () => ref.current());
        return () => unsavedGuard.setDirtyCheck(formId, null);
    }, [formId]);
}

// The one "discard unsaved changes?" question; mounted once at the app root.
export const UnsavedGuardDialog = observer(function UnsavedGuardDialog() {
    if (!unsavedGuard.pendingLeave) return null;
    return (
        <div className="unsaved_guard">
            <ConfirmDialog focusStart="cancel"
                title={t("unsaved_title")}
                message={t("unsaved_message")}
                confirmLabel={t("unsaved_discard")}
                cancelLabel={t("unsaved_keep")}
                danger
                onConfirm={() => unsavedGuard.discardAndLeave()}
                onCancel={() => unsavedGuard.keepEditing()}
            />
        </div>
    );
});
