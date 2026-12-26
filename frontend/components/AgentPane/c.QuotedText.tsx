import React from "react";
import { QuoteBlock } from "./quote";
import { splitQuotes } from "./quote/text";

// Plain message text (a `pre`) where lines starting with "> " show as a quote block. The one renderer for every plain
// text message of the chat views. Every part is its own block, so no line break text sits between the parts.
export function QuotedText(props: { text: string; className?: string; preRef?: React.Ref<HTMLPreElement>; style?: React.CSSProperties }) {
    return (
        <pre ref={props.preRef} className={`agent_pane__item_pre${props.className ? " " + props.className : ""}`} style={props.style}>
            {splitQuotes(props.text).map((part, i) =>
                part.quoted
                    ? <QuoteBlock key={i} text={part.text} />
                    : <span key={i} className="agent_pane__user_plain">{part.text}</span>)}
        </pre>
    );
}
