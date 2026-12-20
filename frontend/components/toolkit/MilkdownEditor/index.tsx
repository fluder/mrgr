import React, { useCallback, useEffect, useRef } from "react";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { isTouchDevice } from "@/utils/device";
import { useInputEvent } from "@/components/toolkit/InputProvider";
import { suppressNativeMobileKeyboard } from "@/utils/suppress_native_mobile_keyboard";
import { SWIPE_GUARD_CLASS } from "@/utils/swipe";
import { VirtualKeyboard } from "@/components/toolkit/VirtualKeyboard";
import { Dialog } from "@/components/toolkit/Dialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import { MilkdownEditorStore } from "./store";
import { MilkdownToolbar } from "./c.Toolbar";
import "./s.milkdown_editor.css";

const IS_TOUCH = isTouchDevice();

const LinkDialog = observer((props: { store: MilkdownEditorStore }) => {
    const store = props.store;
    return (
        <Dialog title={t("md_link_title")} onClose={() => store.cancelLink()}>
            <TextInput
                value={store.linkHref}
                onChange={v => store.setLinkHref(v)}
                onEnter={() => store.confirmLink()}
                placeholder="https://"
                autoFocus
            />
            <div className="milkdown_editor__dialog_actions">
                <Clickable onClick={() => store.cancelLink()}>
                    <button className="milkdown_editor__tool_btn">{t("settings_cancel")}</button>
                </Clickable>
                <Clickable onClick={() => store.confirmLink()}>
                    <button className="milkdown_editor__tool_btn">{t("md_link_ok")}</button>
                </Clickable>
            </div>
        </Dialog>
    );
});

// WYSIWYG markdown editor. `value` is read once when the editor is created: remount
// (key) to load another document. Edits are reported as markdown through `onChange`.
export const MilkdownEditor = container((props: {
    store: MilkdownEditorStore;
    value: string;
    fontSize: number;
    onChange: (markdown: string) => void;
    compact?: boolean;
    onFiles?: (files: File[]) => void;
    resolveImage?: (src: string) => Promise<string | null>;
}) => {
    const store = props.store;
    const rootRef = useRef<HTMLDivElement>(null);
    const spacerRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        store.isTouch = IS_TOUCH;
        store.attach(rootRef.current!);
        const stop = IS_TOUCH ? suppressNativeMobileKeyboard(rootRef.current!) : () => {};
        const onPopState = () => store.handlePopState();
        if (IS_TOUCH) window.addEventListener("popstate", onPopState);
        return () => {
            stop();
            window.removeEventListener("popstate", onPopState);
            store.dispose();
        };
    }, []);

    // The editor's contenteditable is created after attach: patch its inputmode once ready.
    useEffect(() => {
        if (!IS_TOUCH || !store.ready) return;
        rootRef.current?.querySelectorAll<HTMLElement>("[contenteditable]").forEach(el => el.setAttribute("inputmode", "none"));
    }, [store.ready]);

    // Image files from the clipboard or a drop go to onFiles; text always wins over a pasted image.
    const imagesOf = (list: FileList) => Array.from(list).filter(f => f.type.startsWith("image/"));
    const onPaste = (e: React.ClipboardEvent) => {
        const files = imagesOf(e.clipboardData.files);
        if (files.length === 0 || e.clipboardData.types.includes("text/plain")) return;
        e.preventDefault();
        store.onFiles(files);
    };
    const hasFiles = (e: React.DragEvent) => Array.from(e.dataTransfer.types).includes("Files");
    const onDragOver = (e: React.DragEvent) => { if (hasFiles(e)) e.preventDefault(); };
    const onDrop = (e: React.DragEvent) => {
        if (!hasFiles(e)) return;
        e.preventDefault();
        const files = imagesOf(e.dataTransfer.files);
        if (files.length) store.onFiles(files);
    };

    useInputEvent("tap", () => {
        if (IS_TOUCH) store.openVkb();
    }, [store], { target: rootRef });

    const onVkbHeight = useCallback((h: number) => {
        if (spacerRef.current) spacerRef.current.style.height = `${h}px`;
    }, []);

    return (
        <>
            <div className={`milkdown_editor ${store.compact ? "milkdown_editor--compact " : ""}${SWIPE_GUARD_CLASS}`}
                 onPaste={onPaste} onDragOver={onDragOver} onDrop={onDrop}>
                <MilkdownToolbar store={store} />
                <div className="milkdown_editor__scroll" style={{ fontSize: store.fontSize }}>
                    <div ref={rootRef} className="milkdown_editor__root" />
                    {IS_TOUCH && <div ref={spacerRef} />}
                </div>
            </div>
            {store.linkDialogOpen && <LinkDialog store={store} />}
            {IS_TOUCH && (
                <VirtualKeyboard
                    visible={store.vkbVisible}
                    collapsed={store.vkbCollapsed}
                    initialCollapsed
                    disableAutoClose
                    enableSplitter
                    onKey={store.handleVkbKey}
                    onHeightChange={onVkbHeight}
                    onVisibilityChange={store.applyVkbVisible}
                    onCollapsedChange={store.applyVkbCollapsed}
                />
            )}
        </>
    );
}, MilkdownEditorStore);
