import React from "react";
import { createPortal } from "react-dom";
import "./s.selection_menu.css";

export interface SelectionPillButton {
    label: string;
    onClick: () => void;
}

// pointerdown / mousedown default action moves focus and clears the selection: it is prevented, the click still comes
const keep = { onPointerDown: (e: React.SyntheticEvent) => e.preventDefault(), onMouseDown: (e: React.SyntheticEvent) => e.preventDefault() };

// The pill of actions on a selection, fixed on the page; the owner places it through the ref. `note` is shown instead of buttons.
export const SelectionPill = React.forwardRef<HTMLDivElement, {
    buttons: (SelectionPillButton | false)[];
    note?: string;
    testId?: string;
    className?: string;
    container?: HTMLElement | null;   // layer to draw in, the page body without it
    keepsKeyboard?: boolean;          // a press on it leaves the on-screen keyboard open
}>(function SelectionPill(props, ref) {
    return createPortal(
        <div className={props.className ? `selection_menu ${props.className}` : "selection_menu"} ref={ref} data-testid={props.testId} data-keeps-keyboard={props.keepsKeyboard || undefined}>
            {props.note
                ? <span className="selection_menu__note">{props.note}</span>
                : props.buttons.map(button => button && (
                    <button key={button.label} type="button" className="selection_menu__btn" {...keep} onClick={button.onClick}>{button.label}</button>
                ))}
        </div>,
        props.container ?? document.body,
    );
});
