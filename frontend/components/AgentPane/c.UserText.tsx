import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { Markdown as MarkdownView } from "@/components/toolkit/Markdown";
import { t } from "@/i18n";
import { QuotedText } from "./c.QuotedText";
import { useOpenAtHit } from "./search/hit";

// A user message collapses to this many lines; the expanded flag lives in the owner, keyed by event id.
const USER_TEXT_MAX_LINES = 12;

export function UserText(props: { text: string; isExpanded: boolean; toggle: () => void; markdown?: boolean }) {
    const preRef = React.useRef<HTMLPreElement>(null);
    const mdRef = React.useRef<HTMLDivElement>(null);
    const [overflows, setOverflows] = React.useState(false);
    // Measured against the line limit, not the current clamp, so it holds in both states.
    React.useLayoutEffect(() => {
        const el = preRef.current ?? mdRef.current;
        if (!el) return;
        const measure = () => {
            const lh = parseFloat(getComputedStyle(el).lineHeight) || 19.5;
            setOverflows(el.scrollHeight > lh * USER_TEXT_MAX_LINES + 2);
        };
        measure();
        const ro = new ResizeObserver(measure);
        ro.observe(el);
        return () => ro.disconnect();
    }, [props.text]);
    useOpenAtHit(props.text, props.isExpanded, props.toggle);
    const collapsed = overflows && !props.isExpanded;
    return (
        <div className={`agent_pane__item_content${collapsed ? " agent_pane__item_content--user_collapsed" : ""}`}>
            {props.markdown
                ? <div ref={mdRef} className="agent_pane__user_text" style={{ "--user-text-lines": USER_TEXT_MAX_LINES } as React.CSSProperties}><MarkdownView text={props.text} /></div>
                : <QuotedText text={props.text} preRef={preRef} className="agent_pane__user_text" style={{ "--user-text-lines": USER_TEXT_MAX_LINES } as React.CSSProperties} />}
            {overflows && (
                <Clickable onClick={props.toggle}>
                    <button className="agent_pane__collapse_btn">{t(props.isExpanded ? "agent_pane_show_less" : "agent_pane_show_more")}</button>
                </Clickable>
            )}
        </div>
    );
}
