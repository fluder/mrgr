import React, { useLayoutEffect, useRef, useState } from "react";
import { isImeKey } from "@/utils/ime";
import { isTouchDevice } from "@/utils/device";

/** Which button has the focus when a dialog opens: the action, or Cancel for one that destroys something. */
export type DialogFocusStart = "main" | "cancel";

const TEXT_INPUT_TYPES = ["text", "password", "number", "email", "url", "search"];

// What each dialog box was opened from.
const openers = new WeakMap<Element, Element>();

// Whether an element is in the box, or in a dialog that was opened from the box.
function isFrom(box: Element, element: Element | null | undefined): boolean {
    while (element) {
        if (box.contains(element)) return true;
        const upper = element.closest("[data-dialog-box]");
        element = upper && openers.get(upper);
    }
    return false;
}

/**
 * The box of a dialog: it takes the focus on open and gives it back on close.
 * Buttons are marked with data-dialog-button="main" / "cancel".
 */
export function DialogBox(props: React.HTMLAttributes<HTMLDivElement> & {
    focusStart?: DialogFocusStart;
    /** Enter in a single-line field presses the main button. */
    fieldEnter?: boolean;
}) {
    const { focusStart = "main", fieldEnter, children, ...rest } = props;
    const ref = useRef<HTMLDivElement>(null);
    // Read while rendering: a field with autoFocus takes the focus before any effect of this component runs.
    const [opener] = useState(() => document.activeElement as HTMLElement | null);

    const startButton = () => ref.current!.querySelector<HTMLButtonElement>(`[data-dialog-button="${focusStart}"]:not(:disabled)`);

    useLayoutEffect(() => {
        const box = ref.current!;
        if (opener) openers.set(box, opener);
        if (!box.contains(document.activeElement)) {
            (startButton() ?? box).focus({ preventScroll: true });
        }
        return () => {
            const active = document.activeElement;
            // The focus has already moved elsewhere: leave it there.
            // A question over this dialog may close together with it (discarding its changes), and still has the focus.
            if (active && active !== document.body && !isFrom(box, active)) return;
            if (!opener?.isConnected || opener === document.body) return;
            // Focusing a field on a touch screen would open the keyboard.
            if (isTouchDevice() && opener.matches("input, textarea, [contenteditable=true]")) return;
            opener.focus({ preventScroll: true });
        };
    }, []);

    const isOwn = (target: HTMLElement) =>
        ref.current!.contains(target) && target.closest("[data-dialog-box]") === ref.current;

    // A held Enter, such as the one that opened the dialog, presses nothing. Textareas keep repeating new lines.
    const onKeyDownCapture = (e: React.KeyboardEvent<HTMLDivElement>) => {
        const target = e.target as HTMLElement;
        if (e.key !== "Enter" || !e.repeat || target.tagName === "TEXTAREA" || target.isContentEditable) return;
        e.preventDefault();
        e.stopPropagation();
    };

    // Enter on a button is the browser's own click; this covers the box itself and single-line fields.
    const onKeyDown = (e: React.KeyboardEvent<HTMLDivElement>) => {
        const target = e.target as HTMLElement;
        if (e.key !== "Enter" || e.defaultPrevented || isImeKey(e)) return;
        if (e.shiftKey || e.ctrlKey || e.altKey || e.metaKey || !isOwn(target)) return;
        let button: HTMLButtonElement | null = null;
        if (target === ref.current) button = startButton();
        else if (fieldEnter && target instanceof HTMLInputElement && TEXT_INPUT_TYPES.includes(target.type)) {
            button = ref.current!.querySelector<HTMLButtonElement>('[data-dialog-button="main"]:not(:disabled)');
        }
        if (!button) return;
        e.preventDefault();
        button.click();
    };

    return (
        <div {...rest} ref={ref} tabIndex={-1} data-dialog-box onKeyDownCapture={onKeyDownCapture} onKeyDown={onKeyDown}>
            {children}
        </div>
    );
}
