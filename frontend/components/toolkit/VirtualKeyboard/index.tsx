import React, { useCallback, useEffect, useRef } from "react";
import { container } from "@/utils/mobx";
import { VirtualKeyboardStore } from "./store";
import { CursorDisplay } from "@/components/toolkit/CursorDisplay";
import { setKeyboardTop } from "./overlay";
import "./s.virtual_keyboard.css";
import { Icon } from "@/components/toolkit/Icon";
import type { IconName } from "@/components/toolkit/Icon";

function KeyLabel({ label }: { label: string | { icon: IconName } }) {
    return <>{typeof label === "string" ? label : <Icon name={label.icon} line />}</>;
}


// Enter closes the keyboard before the browser dispatches the tap's click, which would then hit whatever was under
// the key. Cancelling touchstart means no click is made for this touch at all; pointer events still arrive.
function cancelEnterClick(e: TouchEvent) {
    if ((e.target as Element).closest(".vkb__key--enter")) e.preventDefault();
}

export const VirtualKeyboard = container((props: {
    store: VirtualKeyboardStore;
    onKey?: (key: string) => boolean | void;
    onClose?: () => void;
    visible?: boolean;
    value?: string;
    placeholder?: string;
    cursorPos?: number;
    selStart?: number;
    selEnd?: number;
    onCursorMove?: (pos: number) => void;
    onInsertText?: (text: string) => void;
    onSelectAll?: () => void;
    header?: React.ReactNode;  // over the embedded edit box
    showEmbedded?: boolean;
    excludeRef?: React.RefObject<Element>;
    disableAutoClose?: boolean;
    stickyControl?: React.ReactNode;
    initialCollapsed?: boolean;
    enableSplitter?: boolean;
    collapsed?: boolean;
    onVisibilityChange?: (visible: boolean) => void;
    onCollapsedChange?: (collapsed: boolean) => void;
    onHeightChange?: (height: number) => void;
    password?: boolean;
    menuX?: number | null;
    onMenu?: (x: number | null) => void;
    oneLine?: boolean;
    /** Lines to show in the embedded input. >1 enables multi-line textarea mode. */
    lines?: number;
}) => {
    const store = props.store;
    const rootRef = useRef<HTMLDivElement | null>(null);
    // Native listener: React registers touchstart as passive, where preventDefault is ignored.
    const setRoot = useCallback((el: HTMLDivElement | null) => {
        rootRef.current = el;
        el?.addEventListener("touchstart", cancelEnterClick, { passive: false });
    }, []);

    // Notify parent of keyboard height so the editor can resize to avoid overlap.
    useEffect(() => {
        if (!store.visible || !rootRef.current || store.collapsed) {
            store.onHeightChange?.(0);
            return;
        }
        const el = rootRef.current;
        const report = () => {
            store.onHeightChange?.(el.offsetHeight);
            // Where the keyboard ends up: expanding slides it in, and the measured box is still on the way.
            const slide = new DOMMatrix(getComputedStyle(el).transform).m42;
            setKeyboardTop(el.getBoundingClientRect().top - slide);
        };
        report();
        const obs = new ResizeObserver(report);
        obs.observe(el);
        window.addEventListener("resize", report);
        return () => {
            obs.disconnect();
            window.removeEventListener("resize", report);
            store.onHeightChange?.(0);
            setKeyboardTop(null);
        };
    }, [store.visible, store.collapsed]);

    // Reset collapsed state when keyboard is hidden.
    useEffect(() => {
        if (!store.visible) store.setCollapsed(props.initialCollapsed ?? false);
    }, [store.visible]);

    // Closing the keyboard ends the capitals lock.
    useEffect(() => {
        if (!store.visible) return;
        return () => store.unlockShift();
    }, [store.visible]);

    // Close (or collapse) when the user taps outside the keyboard.
    useEffect(() => {
        if (!store.visible || store.disableAutoClose) return;
        const handler = (e: PointerEvent) => {
            if (rootRef.current && !rootRef.current.contains(e.target as Node)) {
                // Don't close when the tap is on the trigger input itself —
                // it handles cursor repositioning and keeps the keyboard open.
                if (props.excludeRef?.current?.contains(e.target as Node)) return;
                // Controls marked so act with the keyboard open: closing it on the press would move them
                // away before the click.
                if ((e.target as Element).closest?.("[data-keeps-keyboard]")) return;
                // When splitter is present, outside tap only collapses — never hides.
                if (store.enableSplitter) {
                    if (!store.collapsed) store.setCollapsed(true);
                    return;
                }
                store.onClose?.();
            }
        };
        document.addEventListener("pointerdown", handler, { capture: true });
        return () => document.removeEventListener("pointerdown", handler, { capture: true });
    }, [store.visible, store.disableAutoClose]);

    if (!store.visible) return null;

    return (
        <div
            ref={setRoot}
            className={"vkb" + (store.collapsed ? " vkb--collapsed" : "")}
            onPointerDown={(e) => { e.preventDefault(); e.stopPropagation(); }}
        >
            {store.enableSplitter && (
                <div
                    className={"vkb__splitter" + (store.collapsed ? " vkb__splitter--collapsed" : "")}
                    onPointerDown={(e) => { e.preventDefault(); e.stopPropagation(); store.setCollapsed(!store.collapsed); }}
                >
                    {props.stickyControl && (
                        <div className="vkb__splitter_control">{props.stickyControl}</div>
                    )}
                    <span className="vkb__splitter_chevron" />
                </div>
            )}
            {store.showEmbedded && props.header && <div className="vkb__header">{props.header}</div>}
            {store.showEmbedded && (
                <CursorDisplay
                    className={`vkb__embedded_input${(props.lines ?? 3) > 1 ? ' vkb__embedded_input--multiline' : ''}`}
                    style={(props.lines ?? 3) > 1 ? { '--vkb-lines': props.lines ?? 3 } as React.CSSProperties : undefined}
                    value={store.value}
                    cursorPos={store.cursorPos}
                    selStart={store.selStart}
                    selEnd={store.selEnd}
                    placeholder={store.placeholder}
                    onCursorMove={(pos) => store.onCursorMove(pos)}
                    onInsertText={props.onInsertText}
                    onSelectAll={props.onSelectAll}
                    menuX={props.menuX}
                    onMenu={props.onMenu}
                    oneLine={props.oneLine}
                    password={store.password}
                    lines={props.lines ?? 3}
                />
            )}
            {store.rows.map((row, ri) => (
                <div key={ri} className="vkb__row">
                    {row.map((key, ki) => (
                        <button
                            key={ki}
                            className={store.getKeyClass(key)}
                            onPointerDown={(e) => {
                                e.preventDefault();
                                (e.currentTarget as HTMLElement).classList.add("vkb__key--pressed");
                                if (key !== "Enter") {
                                    store.handleKey(key);
                                    store.startRepeat(key);
                                }
                            }}
                            onPointerUp={(e) => {
                                (e.currentTarget as HTMLElement).classList.remove("vkb__key--pressed");
                                store.stopRepeat();
                                if (key === "Enter") store.handleKey(key);
                            }}
                            onPointerLeave={(e) => { (e.currentTarget as HTMLElement).classList.remove("vkb__key--pressed"); store.stopRepeat(); }}
                            onPointerCancel={(e) => { (e.currentTarget as HTMLElement).classList.remove("vkb__key--pressed"); store.stopRepeat(); }}
                        >
                            <KeyLabel label={store.getLabel(key)} />
                        </button>
                    ))}
                </div>
            ))}
        </div>
    );
}, VirtualKeyboardStore);
