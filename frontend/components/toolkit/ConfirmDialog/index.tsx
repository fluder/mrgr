import React from "react";
import { Dialog } from "@/components/toolkit/Dialog";
import { Clickable } from "@/components/toolkit/Clickable";
import type { DialogFocusStart } from "@/components/toolkit/Dialog/c.DialogBox";
import { t } from "@/i18n";
import "./s.confirm_dialog.css";

// A yes/no confirmation built on Dialog: a message plus Cancel and a
// confirm button (red when `danger`). Render it conditionally like Dialog.
export function ConfirmDialog(props: {
    title: string;
    message: React.ReactNode;
    confirmLabel: string;
    cancelLabel?: string;
    danger?: boolean;
    confirmDisabled?: boolean;
    /** See Dialog. */
    topOnPhone?: boolean;
    /** Between the message and the buttons. */
    children?: React.ReactNode;
    /** "cancel" for what deletes, resets or discards; "main" for closing and stopping. */
    focusStart: DialogFocusStart;
    onConfirm: () => void;
    onCancel: () => void;
}) {
    return (
        <Dialog title={props.title} onClose={props.onCancel} focusStart={props.focusStart} topOnPhone={props.topOnPhone}>
            <p className="confirm_dialog__message">{props.message}</p>
            {props.children}
            <div className="confirm_dialog__actions">
                <Clickable onClick={props.onCancel}>
                    <button className="confirm_dialog__btn confirm_dialog__btn--cancel" data-dialog-button="cancel">
                        {props.cancelLabel ?? t("settings_cancel")}
                    </button>
                </Clickable>
                <Clickable onClick={props.onConfirm}>
                    <button data-dialog-button="main" disabled={props.confirmDisabled} className={"confirm_dialog__btn " + (props.danger ? "confirm_dialog__btn--danger" : "confirm_dialog__btn--confirm")}>
                        {props.confirmLabel}
                    </button>
                </Clickable>
            </div>
        </Dialog>
    );
}
