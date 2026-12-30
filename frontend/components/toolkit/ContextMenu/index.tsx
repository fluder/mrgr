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
    /** Fixed entries. Leave out when the entries come with `show()`: a passed list replaces them on every render. */
    options?: ContextMenuOption[];
    isVisible?: boolean;
    onClose?: () => any;
    onSelect?: (value: string) => any;
    className?: string;
    // The field a dropdown belongs to: the menu is placed beside it instead of at x/y.
    anchor?: React.RefObject<HTMLElement | null>;
    placement?: "top" | "bottom";
    /** With an anchor: never wider than it. */
    fitAnchor?: boolean;
}) => {
    const store = props.store;

    return (
        <div className={"context_menu" + (store.isVisible ? "" : " context_menu--closed") + (store.className ? " " + store.className : "")}>
            <ContextMenuPopup store={store} anchor={props.anchor} placement={props.placement} fitAnchor={props.fitAnchor} />
        </div>
    );
}, ContextMenuStore);


const VIEWPORT_MARGIN = 4;

const ANCHOR_GAP = 2;

// The area a menu may use: the visual viewport (keyboard excluded) limited to the app content,
// which on mobile ends above the bottom bar. A dialog covers that bar, so a trigger outside
// the content may use the whole viewport.
function visibleBounds(trigger?: Element) {
    const vv = window.visualViewport;
    const b = {
        left: vv?.offsetLeft ?? 0,
        top: vv?.offsetTop ?? 0,
        right: (vv?.offsetLeft ?? 0) + (vv?.width ?? window.innerWidth),
        bottom: (vv?.offsetTop ?? 0) + (vv?.height ?? window.innerHeight),
    };
    const content = document.querySelector(".app__content")?.getBoundingClientRect();
    const covering = trigger && !trigger.closest(".app__content");
    if (!covering && content && content.width > 0 && content.height > 0) {
        b.left = Math.max(b.left, content.left);
        b.top = Math.max(b.top, content.top);
        b.right = Math.min(b.right, content.right);
        b.bottom = Math.min(b.bottom, content.bottom);
    }
    return b;
}

// Where a popup that belongs to a field goes: on the preferred side (the other one when it doesn't
// fit and there is more room there), inside the visible area and no taller than that room.
export function anchoredPosition(anchor: Element, width: number, height: number, placement: "top" | "bottom" = "bottom") {
    const rect = anchor.getBoundingClientRect();
    const b = visibleBounds(anchor);
    const left = Math.max(b.left + VIEWPORT_MARGIN, Math.min(rect.left, b.right - Math.max(width, rect.width) - VIEWPORT_MARGIN));
    const above = rect.top - b.top - ANCHOR_GAP - VIEWPORT_MARGIN;
    const below = b.bottom - rect.bottom - ANCHOR_GAP - VIEWPORT_MARGIN;
    const fitsPreferred = height <= (placement === "top" ? above : below);
    const openUp = fitsPreferred ? placement === "top" : above > below;
    // Anchor the edge that faces the field, so a height change (filtering) doesn't move it.
    return {
        left,
        top: openUp ? "auto" : rect.bottom + ANCHOR_GAP,
        bottom: openUp ? window.innerHeight - rect.top + ANCHOR_GAP : "auto",
        maxHeight: Math.max(0, openUp ? above : below),
        minWidth: rect.width,
    };
}

// Runs `update` now and whenever the field a popup hangs on may have moved.
export function followAnchor(update: () => void) {
    update();
    window.addEventListener("resize", update);
    window.visualViewport?.addEventListener("resize", update);
    // Capture phase: any scrolling ancestor moves the field.
    window.addEventListener("scroll", update, true);
    return () => {
        window.removeEventListener("resize", update);
        window.visualViewport?.removeEventListener("resize", update);
        window.removeEventListener("scroll", update, true);
    };
}

const ContextMenuPopup = observer((props: {
    store: ContextMenuStore;
    anchor?: React.RefObject<HTMLElement | null>;
    placement?: "top" | "bottom";
    fitAnchor?: boolean;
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
        // A field's dropdown takes the keys first: inside a dialog that holds the focus, Enter would
        // press the dialog's main button before it picks the entry.
        const capture = !!props.anchor;
        document.addEventListener("keydown", keyHandler, capture);
        return () => {
            document.removeEventListener("keydown", keyHandler, capture);
        };
    }, []);

    const [anchoredPos, setAnchoredPos] = useState<ReturnType<typeof anchoredPosition> | null>(null);

    useLayoutEffect(() => {
        if (!props.anchor || !store.isVisible) {
            setAnchoredPos(null);
            return;
        }
        return followAnchor(() => {
            const el = ref.current;
            const anchor = props.anchor?.current;
            if (!el || !anchor) return;
            const height = el.scrollHeight + 2;
            const place = () => anchoredPosition(anchor, el.offsetWidth, height, props.placement);
            // The limited height can bring a scrollbar that widens the menu: measure again with it.
            el.style.minWidth = `${anchor.getBoundingClientRect().width}px`;
            if (props.fitAnchor) el.style.maxWidth = `${anchor.getBoundingClientRect().width}px`;
            el.style.maxHeight = `${place().maxHeight}px`;
            setAnchoredPos(place());
        });
    }, [store.isVisible, store.options, props.placement]);

    useEffect(() => {
        if (!props.anchor || store.focusedOptionIndex === null) return;
        ref.current?.children[store.focusedOptionIndex]?.scrollIntoView({ block: "nearest" });
    }, [store.focusedOptionIndex]);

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
        // First pass of an anchored menu: measure at the natural size without flashing at the wrong spot.
        ...(props.anchor ? (anchoredPos ?? { left: 0, top: 0, visibility: "hidden" as const }) : {}),
        ...(!store.isVisible ? { opacity: 0, pointerEvents: "none" } : {}),
    };

    const content = (
        <>
        <DismissBackdrop className="context_menu__backdrop" open={store.isVisible} onDismiss={() => store.close()} />
        <ul className={"context_menu__popup" + (props.anchor ? " context_menu__popup--anchored" : "") + (store.isVisible ? "" : " context_menu__popup--closed")} ref={ref} style={style}>
            {(store.options || []).map((option, i) => (
                <li
                    key={option.value}
                    className={
                        "context_menu__option" +
                        (option.isDisabled ? " disabled" : "") +
                        (store.focusedOptionIndex === i ? " focused" : "")
                    }
                    onClick={() => store.selectOption(i)}
                    // Picking keeps the focus where it was: the menu is on the body, outside its dialog.
                    onMouseDown={props.anchor ? e => e.preventDefault() : undefined}
                    onMouseEnter={() => store.focusOption(i)}
                >
                    {option.content ?? option.title}
                    {option.note && <span className="context_menu__option_note">{option.note}</span>}
                </li>
            ))}
        </ul>
        </>
    );

    // A menu opened at a pointer position is rendered on the body: inside the app content it would
    // sit under the mobile bottom bar (the content is its own stacking layer), and the bar would
    // stay tappable while the menu is open.
    // A field's dropdown as well: a dialog's overflow would cut it.
    return hasCoords || props.anchor ? createPortal(content, document.body) : content;
});
