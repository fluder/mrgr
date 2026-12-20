import React, { useRef } from "react";
import { useAction } from "@/components/toolkit/InputProvider";
import "./s.dialog.css";


export function Dialog(props: {
    title: string;
    onClose: () => void;
    wide?: boolean;
    /** Phone width: the box fills almost the whole screen (a body child may then use the height). */
    fillOnPhone?: boolean;
    children: React.ReactNode;
}) {
    const overlayRef = useRef<HTMLDivElement>(null);

    useAction('dialog', 'close', props.onClose, [props.onClose]);

    return (
        <div
            className="dialog__overlay"
            data-input-component="dialog"
            data-input-focus="move"
            ref={overlayRef}
            onMouseDown={e => { if (e.target === overlayRef.current) props.onClose(); }}
        >
            <div className={`dialog__box${props.wide ? " dialog__box--wide" : ""}${props.fillOnPhone ? " dialog__box--fill-phone" : ""}`}>
                <div className="dialog__header">
                    <span className="dialog__title">{props.title}</span>
                    <button className="dialog__close" onClick={props.onClose}>✕</button>
                </div>
                <div className="dialog__body">
                    {props.children}
                </div>
            </div>
        </div>
    );
}
