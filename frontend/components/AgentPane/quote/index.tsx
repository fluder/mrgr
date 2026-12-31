import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { Markdown } from "@/components/toolkit/Markdown";
import { Icon } from "@/components/toolkit/Icon";
import { t } from "@/i18n";
import { Folded } from "../c.Folded";
import "./s.quote.css";

// A quoted text with its edge, its Markdown rendered. `question`: the quote of a question to the user (orange edge instead of grey).
export function QuoteBlock(props: { text: string; question?: boolean }) {
    return <div className={`quote_block${props.question ? " quote_block--question" : ""}`}><Folded part={`quote:${props.text}`} text={props.text}><Markdown text={props.text} /></Folded></div>;
}

// A quote waiting over the input, on one line; not editable, only removable.
export function QuoteBar(props: { text: string; question?: boolean; onRemove: () => void }) {
    return (
        <div className="quote_bar" data-testid="quote-bar">
            <QuoteBlock text={props.text} question={props.question} />
            <Clickable onClick={props.onRemove}>
                <button className="quote_bar__remove" aria-label={t("agent_quote_remove")} title={t("agent_quote_remove")}><Icon name="x" line /></button>
            </Clickable>
        </div>
    );
}

// Quotes a whole message: in a message's label, between the react and the pin button and in their look.
export function QuoteButton(props: { onPress: () => void }) {
    return (
        <button type="button" className="react_button" title={t("team_quote")} aria-label={t("team_quote")} data-testid="quote-button" data-keeps-keyboard
                onClick={e => { e.stopPropagation(); props.onPress(); }}>
            <Icon name="quote" />
        </button>
    );
}
