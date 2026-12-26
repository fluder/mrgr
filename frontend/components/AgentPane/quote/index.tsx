import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { Markdown } from "@/components/toolkit/Markdown";
import { t } from "@/i18n";
import "./s.quote.css";

// A quoted text with its edge, its Markdown rendered. `question`: the quote of a question to the user (orange edge instead of grey).
export function QuoteBlock(props: { text: string; question?: boolean }) {
    return <div className={`quote_block${props.question ? " quote_block--question" : ""}`}><Markdown text={props.text} /></div>;
}

// A quote waiting over the input, on one line; not editable, only removable.
export function QuoteBar(props: { text: string; question?: boolean; onRemove: () => void }) {
    return (
        <div className="quote_bar" data-testid="quote-bar">
            <QuoteBlock text={props.text} question={props.question} />
            <Clickable onClick={props.onRemove}>
                <button className="quote_bar__remove" aria-label={t("agent_quote_remove")} title={t("agent_quote_remove")}>×</button>
            </Clickable>
        </div>
    );
}
