import React, { useRef } from "react";
import { createPortal } from "react-dom";
import { useAction } from "@/components/toolkit/InputProvider";
import { DialogBox, type DialogFocusStart } from "./c.DialogBox";
import "./s.dialog.css";
import { Icon } from "@/components/toolkit/Icon";


export function Dialog(props: {
    title: string;
    onClose: () => void;
    wide?: boolean;
    /** Phone width: the box fills almost the whole screen (a body child may then use the height). */
    fillOnPhone?: boolean;
    /** Wider than the phone layout: the box has a fixed size of most of the window, whatever its content. */
    fillOnDesktop?: boolean;
    /** Phone width: the box stands at the top instead of the centre, above the on-screen keyboard. */
    topOnPhone?: boolean;
    /** Render in the body, above the settings overlay (z-index 2000) and outside the pane it is opened from. */
    onTop?: boolean;
    focusStart?: DialogFocusStart;
    children: React.ReactNode;
}) {
    const overlayRef = useRef<HTMLDivElement>(null);

    // Registered once per dialog, so a re-render of a lower dialog does not take Escape from the one on top.
    const onCloseRef = useRef(props.onClose);
    onCloseRef.current = props.onClose;
    useAction('dialog', 'close', () => onCloseRef.current(), []);

    const overlay = (
        <div
            className={`dialog__overlay${props.onTop ? " dialog__overlay--top" : ""}${props.topOnPhone ? " dialog__overlay--top-on-phone" : ""}`}
            data-input-component="dialog"
            data-input-focus="move"
            ref={overlayRef}
            onMouseDown={e => { if (e.target === overlayRef.current) props.onClose(); }}
        >
            <DialogBox focusStart={props.focusStart} fieldEnter className={`dialog__box${props.wide ? " dialog__box--wide" : ""}${props.fillOnPhone ? " dialog__box--fill-phone" : ""}${props.fillOnDesktop ? " dialog__box--fill-desktop" : ""}`}>
                <div className="dialog__header">
                    <span className="dialog__title">{props.title}</span>
                    <button className="dialog__close" onClick={props.onClose} aria-label="Close"><Icon name="x" line /></button>
                </div>
                <div className="dialog__body">
                    {props.children}
                </div>
            </DialogBox>
        </div>
    );
    return props.onTop ? createPortal(overlay, document.body) : overlay;
}
