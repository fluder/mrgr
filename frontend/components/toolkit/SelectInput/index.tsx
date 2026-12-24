import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { ContextMenuOption } from "@/components/toolkit/ContextMenu/store";
import { Badge } from "@/components/toolkit/Badge";
import { TextInput } from "@/components/toolkit/TextInput";
import { isTouchDevice } from "@/utils/device";
import { SelectInputStore, SelectInputOption, SelectInputSubmenu } from "./store";
import "./s.select_input.css";


export type { SelectInputOption, SelectInputSubmenu };

export const SelectInput = container((props: {
    store: SelectInputStore;
    value: string | null;
    options: SelectInputOption[];
    onChange?: (value: string | null) => any;
    className?: string;
    placeholder?: string;
    searchable?: boolean;
    searchPlaceholder?: string;
    allowCustom?: boolean;
    customTitle?: (query: string) => string;
    emptyText?: string;
    placement?: "bottom" | "top";
    submenus?: SelectInputSubmenu[] | null;
    valueContent?: React.ReactNode;
    isDisabled?: boolean;
    tooltip?: string;
    testId?: string;
}) => {
    const store = props.store;
    const rootRef = useRef<HTMLDivElement>(null);
    const selected = store.getOption(store.value);
    const displayTitle = store.getTitle(store.value) || store.placeholder || "";

    return (
        <div
            ref={rootRef}
            data-testid={props.testId}
            className={
                "select_input" +
                (store.className ? " " + store.className : "") +
                (store.isPopupVisible ? " expanded" : "") +
                (store.placement === "top" ? " select_input--top" : "") +
                (store.isDisabled ? " select_input--disabled" : "")
            }
        >
            {store.searchable ? (
                store.isPopupVisible && <SearchPopup store={store} anchorRef={rootRef} />
            ) : (
                <ContextMenu
                    isVisible={store.isPopupVisible && !!(store.options && store.options.length)}
                    options={store.options as ContextMenuOption[]}
                    onClose={store.hidePopup}
                    onSelect={store.changeValue}
                />
            )}
            <Badge
                className="select_input_wrapper"
                onClick={() => store.togglePopup()}
            >
                <span className={"select_input__value" + (!store.getTitle(store.value) && store.placeholder ? " select_input__value--placeholder" : "")} title={store.tooltip || undefined}>{store.valueContent ?? selected?.content ?? displayTitle}</span>
                <span className="select_input__arrow" />
            </Badge>
        </div>
    );
}, SelectInputStore);


const VIEWPORT_MARGIN = 8;
const ANCHOR_GAP = 2;

type PopupPosition = { left: number; top?: number; bottom?: number; minWidth: number };

// Place the fixed popup next to the anchor on the preferred side, flipping when the other side
// has more room, and slide it horizontally to stay inside the viewport.
function computePosition(anchor: DOMRect, popup: DOMRect, placement: "top" | "bottom"): PopupPosition {
    const vw = window.innerWidth;
    const vh = window.innerHeight;
    const width = Math.max(popup.width, anchor.width);
    const left = Math.max(VIEWPORT_MARGIN, Math.min(anchor.left, vw - width - VIEWPORT_MARGIN));
    const above = anchor.top - VIEWPORT_MARGIN;
    const below = vh - anchor.bottom - VIEWPORT_MARGIN;
    const fitsPreferred = popup.height + ANCHOR_GAP <= (placement === "top" ? above : below);
    const openUp = fitsPreferred ? placement === "top" : above > below;
    // Anchor the edge that faces the trigger, so filtering (height changes) doesn't move it.
    return openUp
        ? { left, bottom: vh - anchor.top + ANCHOR_GAP, minWidth: anchor.width }
        : { left, top: anchor.bottom + ANCHOR_GAP, minWidth: anchor.width };
}

const SearchPopup = observer((props: { store: SelectInputStore; anchorRef: React.RefObject<HTMLDivElement> }) => {
    const store = props.store;
    const popupRef = useRef<HTMLDivElement>(null);
    const [position, setPosition] = useState<PopupPosition | null>(null);
    const submenu = store.activeSubmenu;
    const rows = store.rows;
    const offset = submenu ? 0 : store.submenuRows.length;

    useEffect(() => {
        const el = popupRef.current?.querySelector<HTMLElement>(".select_input__option.focused");
        el?.scrollIntoView({ block: "nearest" });
    }, [store.focusedIndex, rows.length, submenu]);

    useLayoutEffect(() => {
        const update = () => {
            const anchor = props.anchorRef.current;
            const popup = popupRef.current;
            if (!anchor || !popup) return;
            setPosition(computePosition(anchor.getBoundingClientRect(), popup.getBoundingClientRect(), store.placement));
        };
        update();
        window.addEventListener("resize", update);
        // Capture phase: any scrolling ancestor moves the trigger.
        window.addEventListener("scroll", update, true);
        return () => {
            window.removeEventListener("resize", update);
            window.removeEventListener("scroll", update, true);
        };
    }, [submenu, store.placement]);

    // The search box unmounts inside a submenu; keep focus in the popup so keys still reach it.
    useEffect(() => {
        if (submenu) popupRef.current?.focus();
    }, [submenu]);

    const optionRow = (option: SelectInputOption, i: number, selectedValue: string | null) => (
        <li
            className={
                "select_input__option" +
                (option.isDisabled ? " disabled" : "") +
                (store.focusedIndex === i ? " focused" : "") +
                (selectedValue === option.value ? " selected" : "")
            }
            onClick={() => store.activateRow(i)}
            onMouseEnter={() => store.focusOption(i)}
        >
            <span className="select_input__option_title">{option.title}</span>
            {option.hint && <span className="select_input__option_hint">{option.hint}</span>}
        </li>
    );

    const style: React.CSSProperties = position
        ? { left: position.left, top: position.top ?? "auto", bottom: position.bottom ?? "auto", minWidth: position.minWidth }
        // First pass: measure at the natural size without flashing at the wrong spot.
        : { left: 0, top: 0, visibility: "hidden" };

    let lastGroup: string | null | undefined = undefined;
    // Portal to body so overflow/transform on ancestors can't clip it or make them scroll.
    return createPortal(
        // Carries the owner's className so its popup rules still match; `contents` keeps those styles off body layout.
        <div className={"select_input__portal" + (store.className ? " " + store.className : "")} style={{ display: "contents" }}>
            <div className="select_input__backdrop" onMouseDown={store.hidePopup} onTouchStart={store.hidePopup} />
            <div className="select_input__popup" ref={popupRef} tabIndex={-1} onKeyDown={store.keyDown} style={style}>
                {submenu ? (
                    <ul className="select_input__list">
                        <li className="select_input__option select_input__back" onClick={store.closeSubmenu}>
                            <span className="select_input__option_title">‹ {submenu.title}</span>
                        </li>
                        {submenu.options.map((option, i) => (
                            <React.Fragment key={option.value}>{optionRow(option, i, submenu.value)}</React.Fragment>
                        ))}
                    </ul>
                ) : (
                    <>
                        {offset > 0 && (
                            <ul className="select_input__submenus">
                                {store.submenuRows.map((row, i) => row.kind === "submenu" && (
                                    <li
                                        key={row.submenu.key}
                                        className={"select_input__option select_input__submenu_entry" + (store.focusedIndex === i ? " focused" : "")}
                                        onClick={() => store.activateRow(i)}
                                        onMouseEnter={() => store.focusOption(i)}
                                    >
                                        <span className="select_input__option_title">{row.submenu.title}</span>
                                        <span className="select_input__option_hint">{store.getSubmenuValueTitle(row.submenu)} ›</span>
                                    </li>
                                ))}
                            </ul>
                        )}
                        <TextInput
                            className="select_input__search"
                            value={store.query}
                            onChange={store.setQuery}
                            // The on-screen keyboard's Enter; a hardware one reaches keyDown on the popup.
                            onEnter={() => store.activateRow(store.focusedIndex)}
                            submitOnEnter={false}
                            placeholder={store.searchPlaceholder}
                            // On touch the on-screen keyboard would cover the list; let users tap first.
                            autoFocus={!isTouchDevice()}
                        />
                        <ul className="select_input__list">
                            {rows.length === offset && (
                                <li className="select_input__empty">{store.emptyText}</li>
                            )}
                            {rows.slice(offset).map((row, j) => {
                                if (row.kind !== "option") return null;
                                const option = row.option;
                                const header = option.group && option.group !== lastGroup
                                    ? <li key={`g:${option.group}:${j}`} className="select_input__group">{option.group}</li>
                                    : null;
                                lastGroup = option.group;
                                return (
                                    <React.Fragment key={option.value}>
                                        {header}
                                        {optionRow(option, j + offset, store.value)}
                                    </React.Fragment>
                                );
                            })}
                        </ul>
                    </>
                )}
            </div>
        </div>,
        document.body,
    );
});
