import React from "react";
import { t } from "@/i18n";
import "./s.copy_button.css";

// Small quiet icon button: copies `text` (the full content, resolved at click time) to the clipboard
// and shows a check mark for a moment. className positions it inside the block it belongs to.
// With `label` it is a full-width primary button with that text beside the icon.
export function CopyButton(props: { text: string | (() => string); label?: string; className?: string; onResult?: (ok: boolean) => void }) {
    const [copied, setCopied] = React.useState(false);
    const timer = React.useRef<number>();
    React.useEffect(() => () => window.clearTimeout(timer.current), []);
    const copy = (e: React.MouseEvent) => {
        e.stopPropagation();
        const text = typeof props.text === "function" ? props.text() : props.text;
        // Without a secure context there is no navigator.clipboard: that is a failed copy too.
        new Promise<void>(resolve => resolve(navigator.clipboard.writeText(text))).then(() => {
            props.onResult?.(true);
            setCopied(true);
            window.clearTimeout(timer.current);
            timer.current = window.setTimeout(() => setCopied(false), 1500);
        }).catch(() => props.onResult?.(false));
    };
    const label = copied ? t("agents_auth_copied") : props.label ?? t("agents_auth_copy");
    return (
        <button
            type="button"
            className={"copy_button" + (copied ? " copy_button--copied" : "") + (props.label ? " copy_button--wide" : "") + (props.className ? " " + props.className : "")}
            title={label}
            aria-label={label}
            onClick={copy}
        >
            <svg style={{ width: "0.875rem", height: "0.875rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                {copied
                    ? <path d="M5 12.5l4.5 4.5L19 7.5" />
                    : <><rect x="9" y="9" width="11" height="11" rx="2" /><path d="M5 15V6a2 2 0 0 1 2-2h9" /></>}
            </svg>
            {props.label && (copied ? label : props.label)}
        </button>
    );
}
