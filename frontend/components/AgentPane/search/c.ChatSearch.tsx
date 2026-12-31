import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { TextInput } from "@/components/toolkit/TextInput";
import { isImeKey } from "@/utils/ime";
import { t } from "@/i18n";
import type { ChatHistory } from "../history";
import type { ChatSearchStore } from "./store";
import "./s.chat_search.css";
import { Icon } from "@/components/toolkit/Icon";

// The button in the row under a chat; none for a view without a chat.
export const ChatSearchButton = observer(function ChatSearchButton(props: { history: ChatHistory<any> | null }) {
    const search = props.history?.search;
    if (!search) return null;
    return (
        <Clickable onClick={() => search.open ? search.close() : search.show()}>
            <button className={`agent_pane__toggle_btn chat_search__button${search.open ? " agent_pane__toggle_btn--active" : ""}`}
                    title={t("chat_search_open")} aria-label={t("chat_search_open")} aria-pressed={search.open} data-testid="chat-search-toggle">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" /></svg>
            </button>
        </Clickable>
    );
});

const status = (search: ChatSearchStore) => {
    switch (search.state) {
        case "idle": return "";
        case "searching": return t("chat_search_searching");
        case "loading": return t("chat_search_loading");
        case "failed": return t("chat_search_failed");
        case "old_agent": return t("chat_search_old_agent");
        case "done": return search.hits.length
            ? t("chat_search_count").replace("{i}", String(search.index + 1)).replace("{total}", search.more ? `${search.hits.length}+` : String(search.hits.length))
            : t("chat_search_none");
    }
};

function Step(props: { label: string; disabled?: boolean; onClick: () => void; testId: string; children: React.ReactNode }) {
    return (
        <Clickable onClick={props.onClick}>
            <button className="chat_search__btn" title={props.label} aria-label={props.label} disabled={props.disabled} data-testid={props.testId}>{props.children}</button>
        </Clickable>
    );
}

// Holds the chat of a view. An open search puts its field over the top, directly under the tabs, and the banners of the chat
// make way (the views do not draw them). The field is outside the chat's strip: in a moved (transformed) element our keyboard
// would be placed against that element instead of the screen.
export const ChatSearchFrame = observer(function ChatSearchFrame(props: { history: ChatHistory<any> | null; children: React.ReactNode }) {
    const search = props.history?.search;
    React.useEffect(() => () => search?.close(), [search]);  // also for a chat without a list
    return (
        <div className={`chat_search__frame${search?.open ? " chat_search__frame--open" : ""}`}>
            {props.children}
            {search?.open && <ChatSearchBar search={search} />}
        </div>
    );
});

const ChatSearchBar = observer(function ChatSearchBar(props: { search: ChatSearchStore }) {
    const { search } = props;
    const ref = React.useRef<HTMLDivElement>(null);
    const [keyboard, setKeyboard] = React.useState<object | null>(null);
    // A closing field gives the focus back to where it came from, else to the pane, which hears the next Ctrl+F. Not to a
    // field that opens our keyboard (touch). A layout effect: the field is still in the page when it ends.
    const from = React.useRef<HTMLElement | null>(null);
    React.useLayoutEffect(() => {
        const bar = ref.current!;
        const pane = bar.closest<HTMLElement>(".agent_pane");
        return () => {
            if (!bar.contains(document.activeElement) && document.activeElement !== document.body) return;
            const last = from.current;
            const back = last?.isConnected && (last as HTMLInputElement).inputMode !== "none" ? last : pane;
            back?.focus({ preventScroll: true });
        };
    }, []);
    React.useEffect(() => {
        const input = ref.current?.querySelector("input");
        if (!input) return;
        if (input.inputMode === "none") {  // touch: our own keyboard
            setKeyboard({});
            return;
        }
        input.focus();
        input.select();
    }, [search.focusRequest]);
    const none = !search.hits.length;
    return (
        <div className="chat_search" ref={ref} data-testid="chat-search"
             onFocus={e => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) from.current = e.relatedTarget as HTMLElement | null; }}
             onKeyDownCapture={e => {
                 if (e.key !== "Enter" || !e.shiftKey || isImeKey(e) || !(e.target instanceof HTMLInputElement)) return;
                 e.preventDefault();
                 e.stopPropagation();
                 search.newer();
             }}>
            <TextInput className="chat_search__input" testId="chat-search-input" placeholder={t("chat_search_placeholder")}
                       value={search.text} onChange={v => search.setText(v)} submitOnEnter onEnter={() => search.older()} keyboardRequest={keyboard} />
            <span className="chat_search__count" role="status" data-testid="chat-search-count">{status(search)}</span>
            <Step label={t("chat_search_older")} testId="chat-search-older" disabled={none} onClick={() => search.older()}><Icon name="arrow-up" line /></Step>
            <Step label={t("chat_search_newer")} testId="chat-search-newer" disabled={none} onClick={() => search.newer()}><Icon name="arrow-down" line /></Step>
            <Step label={t("chat_search_close")} testId="chat-search-close" onClick={() => search.close()}><Icon name="x" line /></Step>
        </div>
    );
});
