import React, { useEffect, useRef, useState } from "react";

/**
 * Full-screen layer behind a popup that dismisses it on an outside tap/click and keeps that
 * tap/click from reaching whatever is underneath.
 *
 * The layer has to stay mounted for the whole pointer sequence: if it vanished at pointer-down,
 * the click that ends the sequence would be delivered to the element below it.
 *  - mouse: dismiss on the layer's own click.
 *  - touch: dismiss at touch start (so a scroll/drag outside also closes the popup), keep the layer
 *    mounted until the touch ends, and cancel the touch end so no click is synthesized for the
 *    element underneath.
 *    With `tapOnly` a touch dismisses like a mouse, by the click: a swipe is not a press outside.
 *  - Esc: dismiss while open. Handled in the document capture phase and swallowed, so the same
 *    Esc does not also close a dialog/search pane/editor widget underneath. Focus is never moved
 *    by the popup, so it stays where it was when the popup opened.
 */
export function DismissBackdrop(props: {
    open: boolean;
    onDismiss: () => void;
    className: string;
    tapOnly?: boolean;
}) {
    const [touching, setTouching] = useState(false);
    const dismissRef = useRef(props.onDismiss);
    dismissRef.current = props.onDismiss;

    useEffect(() => {
        if (!props.open) return;
        function onKey(e: KeyboardEvent) {
            if (!e.isTrusted) return;
            if (e.key !== "Escape" || e.isComposing) return;
            // Swallow completely: nothing underneath (dialog, search pane, editor, keybindings)
            // may react to the Esc that closed the popup.
            e.preventDefault();
            e.stopImmediatePropagation();
            dismissRef.current();
        }
        document.addEventListener("keydown", onKey, true);
        return () => {
            document.removeEventListener("keydown", onKey, true);
        };
    }, [props.open]);

    if (!props.open && !touching) return null;

    function endTouch(e: React.TouchEvent) {
        if (e.cancelable) e.preventDefault();
        setTouching(false);
    }

    return (
        <div
            className={props.className}
            onClick={props.onDismiss}
            onContextMenu={(e) => { e.preventDefault(); props.onDismiss(); }}
            onTouchStart={props.tapOnly ? undefined : () => { setTouching(true); props.onDismiss(); }}
            onTouchEnd={props.tapOnly ? undefined : endTouch}
            onTouchCancel={props.tapOnly ? undefined : endTouch}
        />
    );
}
