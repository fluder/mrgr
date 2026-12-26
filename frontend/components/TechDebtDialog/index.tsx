import React from "react";
import { observer } from "mobx-react-lite";
import { Dialog } from "@/components/toolkit/Dialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { Clickable } from "@/components/toolkit/Clickable";
import { TechDebtDialogStore } from "./store";
import { t } from "@/i18n";
import "./s.tech_debt_dialog.css";

export { TechDebtDialogStore } from "./store";

export const TechDebtDialog = observer(({ store }: { store: TechDebtDialogStore }) => {
    const draft = store.draft;
    if (!draft) return null;
    return (
        <Dialog title={store.isEditing ? t("tech_debt_edit_title") : t("tech_debt_add_title")} onClose={() => store.cancel()}>
            <div className="tech_debt_dialog__file" title={draft.file}>{draft.file}</div>
            <label className="tech_debt_dialog__label">{t("tech_debt_line")}</label>
            <TextInput
                className="tech_debt_dialog__input"
                value={draft.line}
                onChange={(v: string) => store.setLine(v)}
                onEnter={() => store.submit()}
                placeholder={t("tech_debt_line_placeholder")}
            />
            <label className="tech_debt_dialog__label">{t("tech_debt_description")}</label>
            <TextInput
                className="tech_debt_dialog__input tech_debt_dialog__description"
                value={draft.description}
                isTextArea
                autoFocus
                onChange={(v: string) => store.setDescription(v)}
                placeholder={t("tech_debt_description_placeholder")}
            />
            {store.error && <div className="tech_debt_dialog__error">{store.error}</div>}
            <div className="tech_debt_dialog__actions">
                <Clickable onClick={() => store.cancel()}>
                    <button className="tech_debt_dialog__btn">{t("settings_cancel")}</button>
                </Clickable>
                <Clickable onClick={() => store.submit()}>
                    <button data-dialog-button="main"
                        className="tech_debt_dialog__btn tech_debt_dialog__btn--primary"
                        disabled={!store.canSubmit}
                    >
                        {store.isSubmitting ? "..." : (store.isEditing ? t("tech_debt_save_btn") : t("tech_debt_add_btn"))}
                    </button>
                </Clickable>
            </div>
        </Dialog>
    );
});
