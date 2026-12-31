import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { ContextMenu, anchoredPosition, followAnchor } from "@/components/toolkit/ContextMenu";
import { ContextMenuOption } from "@/components/toolkit/ContextMenu/store";
import { Badge } from "@/components/toolkit/Badge";
import { TextInput } from "@/components/toolkit/TextInput";
import { isTouchDevice } from "@/utils/device";
import { SelectInputStore, SelectInputOption, SelectInputSubmenu } from "./store";
import "./s.select_input.css";
import { Icon } from "@/components/toolkit/Icon";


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
    /** The open list is never wider than the field (not for searchable lists). */
    fitAnchor?: boolean;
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
                    anchor={rootRef}
                    placement={store.placement}
                    fitAnchor={props.fitAnchor}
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


type PopupPosition = ReturnType<typeof anchoredPosition>;

const SearchPopup = observer((props: { store: SelectInputStore; anchorRef: React.RefObject<HTMLDivElement> }) => {
    const store = props.store;
    const popupRef = useRef<HTMLDivElement>(null);
    const [position, setPosition] = useState<PopupPosition | null>(null);
    const submenu = store.activeSubmenu;
    const rows = store.rows;
    const offset = submenu ? 0 : store.submenuRows.length;
    // Read while rendering: the search box takes the focus before any effect of this component runs.
    const [opener] = useState(() => document.activeElement as HTMLElement | null);

    // In a dialog, closing the list gives the focus back to where it was, else to the dialog:
    // left on the body, Enter and Escape would miss it.
    useLayoutEffect(() => {
        const popup = popupRef.current!;
        const box = props.anchorRef.current?.closest<HTMLElement>("[data-dialog-box]");
        return () => {
            const active = document.activeElement;
            // The focus has already moved elsewhere: leave it there.
            if (!box?.isConnected || (active && active !== document.body && !popup.contains(active))) return;
            // Focusing a field on a touch screen would open the keyboard.
            const usable = opener && box.contains(opener)
                && !(isTouchDevice() && opener.matches("input, textarea, [contenteditable=true]"));
            (usable ? opener : box).focus({ preventScroll: true });
        };
    }, []);

    useEffect(() => {
        const el = popupRef.current?.querySelector<HTMLElement>(".select_input__option.focused");
        el?.scrollIntoView({ block: "nearest" });
    }, [store.focusedIndex, rows.length, submenu]);

    useLayoutEffect(() => {
        return followAnchor(() => {
            const anchor = props.anchorRef.current;
            const popup = popupRef.current;
            if (!anchor || !popup) return;
            const list = popup.querySelector("ul.select_input__list");
            // The height without the limit applied last time.
            const height = popup.offsetHeight + (list ? list.scrollHeight - list.clientHeight : 0);
            setPosition(anchoredPosition(anchor, popup.offsetWidth, height, store.placement));
        });
    }, [submenu, store.placement]);

    // The popup is hidden until it is measured, so nothing in it can take the focus before that.
    // Left on a dialog behind the list, Enter would press the dialog's button.
    const isPlaced = position !== null;
    useEffect(() => {
        const popup = popupRef.current;
        if (!isPlaced || !popup || popup.contains(document.activeElement)) return;
        // On touch the search box would open the keyboard over the list.
        const search = isTouchDevice() ? null : popup.querySelector<HTMLInputElement>("input.select_input__search");
        (search ?? popup).focus({ preventScroll: true });
    }, [isPlaced]);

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
            <span className="select_input__option_title">{option.content ?? option.title}</span>
            {option.hint && <span className="select_input__option_hint">{option.hint}</span>}
        </li>
    );

    // First pass: measure at the natural size without flashing at the wrong spot.
    const style: React.CSSProperties = position ?? { left: 0, top: 0, visibility: "hidden" };

    let lastGroup: string | null | undefined = undefined;
    // Portal to body so overflow/transform on ancestors can't clip it or make them scroll.
    return createPortal(
        // Carries the owner's className so its popup rules still match; `contents` keeps those styles off body layout.
        <div className={"select_input__portal" + (store.className ? " " + store.className : "")} style={{ display: "contents" }}>
            {/* The press must not move the focus off what closing the list has just given it to. */}
            <div className="select_input__backdrop" onMouseDown={e => { e.preventDefault(); store.hidePopup(); }} onTouchStart={store.hidePopup} />
            <div className="select_input__popup" ref={popupRef} tabIndex={-1} onKeyDown={store.keyDown} style={style}>
                {submenu ? (
                    <ul className="select_input__list">
                        <li className="select_input__option select_input__back" onClick={store.closeSubmenu}>
                            <span className="select_input__option_title"><Icon name="chevron-left" /> {submenu.title}</span>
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
                                        <span className="select_input__option_hint">{store.getSubmenuValueTitle(row.submenu)} <Icon name="chevron-right" /></span>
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
