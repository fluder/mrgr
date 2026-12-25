import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { ContextMenuStore, ContextMenuOption } from "./store";
import { DismissBackdrop } from "../DismissBackdrop";
import "./s.context_menu.css";


export type { ContextMenuOption };

export const ContextMenu = container((props: {
    store: ContextMenuStore;
    options: ContextMenuOption[];
    isVisible?: boolean;
    onClose?: () => any;
    onSelect?: (value: string) => any;
    className?: string;
}) => {
    const store = props.store;

    return (
        <div className={"context_menu" + (store.isVisible ? "" : " context_menu--closed") + (store.className ? " " + store.className : "")}>
            <ContextMenuPopup store={store} />
        </div>
    );
}, ContextMenuStore);


const VIEWPORT_MARGIN = 4;

// The area a menu may use: the visual viewport (keyboard excluded) limited to the app content,
// which on mobile ends above the bottom bar.
function visibleBounds() {
    const vv = window.visualViewport;
    const b = {
        left: vv?.offsetLeft ?? 0,
        top: vv?.offsetTop ?? 0,
        right: (vv?.offsetLeft ?? 0) + (vv?.width ?? window.innerWidth),
        bottom: (vv?.offsetTop ?? 0) + (vv?.height ?? window.innerHeight),
    };
    const content = document.querySelector(".app__content")?.getBoundingClientRect();
    if (content && content.width > 0 && content.height > 0) {
        b.left = Math.max(b.left, content.left);
        b.top = Math.max(b.top, content.top);
        b.right = Math.min(b.right, content.right);
        b.bottom = Math.min(b.bottom, content.bottom);
    }
    return b;
}

const ContextMenuPopup = observer((props: {
    store: ContextMenuStore;
}) => {
    const store = props.store;
    const ref = useRef<HTMLUListElement>(null);
    const [adjustedPos, setAdjustedPos] = useState<{ left: number; top: number; maxHeight: number } | null>(null);

    useEffect(() => {
        function keyHandler(e: KeyboardEvent) {
            if (!store.isVisible) return;
            // Enter picks the focused entry; its default would also click the button that opened the
            // menu (it still has the focus) and open the menu again.
            if (e.key === "Enter" && store.focusedOptionIndex !== null) e.preventDefault();
            store.keyDown(e);
            e.stopPropagation();
        }
        document.addEventListener("keydown", keyHandler, false);
        return () => {
            document.removeEventListener("keydown", keyHandler);
        };
    }, []);

    // Runs synchronously after DOM mutation, before browser paint — no visible flash.
    useLayoutEffect(() => {
        if (!store.isVisible || store.x === null || store.y === null) {
            setAdjustedPos(null);
            return;
        }
        const el = ref.current;
        if (!el) return;
        const bounds = visibleBounds();
        const maxHeight = Math.max(0, bounds.bottom - bounds.top - 2 * VIEWPORT_MARGIN);
        // Natural height (scrollHeight + 1px borders), independent of a previously applied max-height.
        const natural = el.scrollHeight + 2;
        const height = Math.min(natural, maxHeight);
        const width = el.getBoundingClientRect().width;
        const left = Math.max(bounds.left + VIEWPORT_MARGIN, Math.min(store.x, bounds.right - width - VIEWPORT_MARGIN));
        const minTop = bounds.top + VIEWPORT_MARGIN;
        const maxTop = bounds.bottom - height - VIEWPORT_MARGIN;
        let top = store.y;
        if (top > maxTop) {
            // No room below the pointer: open upwards if it fits there, else slide up into the area.
            top = store.y - height >= minTop ? store.y - height : maxTop;
        }
        top = Math.max(minTop, top);
        setAdjustedPos({ left, top, maxHeight });
    // store.options in deps so we re-measure if items change while visible
    }, [store.isVisible, store.x, store.y, store.options]);

    const hasCoords = store.x !== null && store.y !== null;
    const style: React.CSSProperties = {
        ...(hasCoords ? {
            position: "fixed",
            left: adjustedPos?.left ?? store.x!,
            top:  adjustedPos?.top  ?? store.y!,
            minWidth: "auto",
            ...(adjustedPos ? { maxHeight: adjustedPos.maxHeight, overflowY: "auto" as const } : {}),
            // hide on first render pass while measuring to avoid position flash
            ...(!adjustedPos ? { visibility: "hidden" } : {}),
        } : {}),
        ...(!store.isVisible ? { opacity: 0, pointerEvents: "none" } : {}),
    };

    const content = (
        <>
        <DismissBackdrop className="context_menu__backdrop" open={store.isVisible} onDismiss={() => store.close()} />
        <ul className={"context_menu__popup" + (store.isVisible ? "" : " context_menu__popup--closed")} ref={ref} style={style}>
            {(store.options || []).map((option, i) => (
                <li
                    key={option.value}
                    className={
                        "context_menu__option" +
                        (option.isDisabled ? " disabled" : "") +
                        (store.focusedOptionIndex === i ? " focused" : "")
                    }
                    onClick={() => store.selectOption(i)}
                    onMouseEnter={() => store.focusOption(i)}
                >
                    {option.content ?? option.title}
                </li>
            ))}
        </ul>
        </>
    );

    // A menu opened at a pointer position is rendered on the body: inside the app content it would
    // sit under the mobile bottom bar (the content is its own stacking layer), and the bar would
    // stay tappable while the menu is open.
    return hasCoords ? createPortal(content, document.body) : content;
});
