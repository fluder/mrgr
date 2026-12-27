import React from "react";
import { observer } from "mobx-react-lite";
import { t } from "@/i18n";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import type { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import { REACTION_EMOJIS, ReactionsStore, groupReactions } from "./reactions";

const EmojiRow = (props: { pick: (emoji: string) => void }) => (
    <div className="reaction_picker" data-testid="reaction-picker">
        {REACTION_EMOJIS.map(e => (
            <button key={e} type="button" className="reaction_picker__emoji" aria-label={e}
                    onClick={(ev) => { ev.stopPropagation(); props.pick(e); }}>{e}</button>
        ))}
    </div>
);

const openEmojis = (store: ReactionsStore, msgId: string, x: number, y: number) =>
    store.openPicker(x, y, msgId, (pick) => <EmojiRow pick={pick} />);

// Right click on a message, or a long press that selects nothing: the react button's choice. Selected text keeps its
// Copy / Quote, links, pictures and controls open nothing.
export const emojisOnContextMenu = (store: ReactionsStore, msgId: string) => (e: React.MouseEvent<HTMLElement>) => {
    const target = e.target as Element;
    if (!e.currentTarget.contains(target) || target.closest("a, button, input, textarea, img, video")) return;
    if (document.getSelection()?.isCollapsed === false) return;
    openEmojis(store, msgId, e.clientX, e.clientY);
};

// The small react button in a message's label: visible on hover with a mouse, always on touch.
export function ReactButton(props: { store: ReactionsStore; msgId: string }) {
    const open = (e: React.MouseEvent<HTMLButtonElement>) => {
        e.stopPropagation();
        const r = e.currentTarget.getBoundingClientRect();
        openEmojis(props.store, props.msgId, r.left, r.bottom + 4);
    };
    return (
        <button type="button" className="react_button" title={t("team_react")} aria-label={t("team_react")} data-testid="react-button" data-keeps-keyboard onClick={open}>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                <circle cx="12" cy="12" r="9" />
                <path d="M8.5 14a4 4 0 0 0 7 0" />
                <path d="M9 9.5h.01M15 9.5h.01" />
                <path d="M19 3v4M17 5h4" />
            </svg>
        </button>
    );
}

// The reactions in a message's header, right of the time (inline, so a new one never moves the message): emoji + count, yours highlighted, a tap toggles yours.
export const ReactionRow = observer(function ReactionRow(props: { store: ReactionsStore; message: TeamMessageData; nameOf: (by: string) => string; readOnly?: boolean }) {
    const groups = groupReactions(props.message);
    if (groups.length === 0) return null;
    return (
        <span className="reaction_row" data-testid="reaction-row">
            {groups.map(g => (
                <button key={g.emoji} type="button" className={`reaction_chip${g.own ? " reaction_chip--own" : ""}`}
                        title={g.by.map(props.nameOf).join(", ")} aria-pressed={g.own} disabled={props.readOnly} data-keeps-keyboard
                        aria-label={`${g.emoji} ${g.count}: ${g.by.map(props.nameOf).join(", ")}`}
                        onClick={() => props.store.toggle(props.message.id, g.emoji)}>
                    <span className="reaction_chip__emoji">{g.emoji}</span>
                    <span className="reaction_chip__count">{g.count}</span>
                </button>
            ))}
        </span>
    );
});

export const ReactionPicker = observer(function ReactionPicker(props: { store: ReactionsStore }) {
    return <ContextMenu store={props.store.menu} options={[]} />;
});
