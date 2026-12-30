import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { t } from "@/i18n";
import "./s.pins.css";

const MAX_SEGMENTS = 4;  // with more pins the strip shows those around the shown one

// Which of several pins is shown: a segment each, the newest on top.
function Strip(props: { index: number; total: number }) {
    const count = Math.min(props.total, MAX_SEGMENTS);
    const start = Math.max(0, Math.min(props.index - 1, props.total - count));
    return (
        <span className="pin_bar__strip" aria-hidden>
            {Array.from({ length: count }, (_, i) =>
                <span key={start + i} className={`pin_bar__segment${start + i === props.index ? " pin_bar__segment--shown" : ""}`} />)}
        </span>
    );
}

// The bar comes and goes above the list, which gets lower or higher at its top: the list is moved by as much, so its
// text stays where it is, up to its very top. A list at its end stays there by itself. A bar that goes there has nothing
// left to scroll back: the list keeps its height as room over the first row, which the next bar takes again.
function useStillList(bar: React.RefObject<HTMLDivElement>) {
    React.useLayoutEffect(() => {
        const el = bar.current!;
        const height = el.offsetHeight;
        const move = (by: number) => {
            const scroller = el.parentElement?.querySelector<HTMLElement>(".virtual_list__host:not([data-following]) > .virtual_list__scroller");
            if (!scroller) return;
            const to = scroller.scrollTop - (Number(scroller.dataset.barRoom) || 0) + by;
            scroller.style.paddingTop = "";
            delete scroller.dataset.barRoom;
            if (to < 0) {  // on top of the list's own padding
                scroller.style.paddingTop = `${parseFloat(getComputedStyle(scroller).paddingTop) - to}px`;
                scroller.dataset.barRoom = String(-to);
            }
            scroller.scrollTop = Math.max(0, to);
        };
        move(height);
        return () => move(-height);
    }, []);
}

// The line over a chat with one of its pinned messages; `index` counts from the newest.
export const PinBar = observer(function PinBar(props: { loading: boolean; text: string; index: number; total: number; onPress: () => void }) {
    const bar = React.useRef<HTMLDivElement>(null);
    useStillList(bar);
    return (
        <div className="pin_bar" data-testid="pin-bar" ref={bar}>
            <Clickable onClick={props.onPress}>
                <button type="button" className="pin_bar__line" data-testid="pin-bar-line">
                    {props.total > 1 && <Strip index={props.index} total={props.total} />}
                    {props.loading
                        ? <span className="pin_bar__loading" role="status" aria-label={t("team_session_loading")} />
                        : <Icon name="pushpin" className="pin_bar__icon" />}
                    <span className="pin_bar__text">{props.text}</span>
                    {props.total > 1 && (
                        <span className="pin_bar__count">
                            {t("team_pin_count").replace("{i}", String(props.index + 1)).replace("{n}", String(props.total))}
                        </span>
                    )}
                </button>
            </Clickable>
        </div>
    );
});

// The pin button in a message's label, beside the react button and in its look. On a pinned message the pin is filled and
// always shown, and a press unpins.
export const PinButton = observer(function PinButton(props: { pinned: boolean; onPress: () => void }) {
    const label = t(props.pinned ? "team_unpin" : "team_pin");
    return (
        <button type="button" className={`react_button pin_button${props.pinned ? " react_button--pinned" : ""}`} title={label} aria-label={label} data-testid="pin-button" data-keeps-keyboard
                onClick={e => { e.stopPropagation(); props.onPress(); }}>
            <Icon name="pushpin" />
        </button>
    );
});

// The line under the chat about a pin; `onUnpin` for a pinned message that can not be reached.
export const PinError = observer(function PinError(props: { text: string; onUnpin?: () => void }) {
    return (
        <div className="member_view__status member_view__status--error" data-testid="pin-error">
            {props.text}
            {props.onUnpin && (
                <Clickable onClick={props.onUnpin}>
                    <button type="button" className="pin_error__unpin" data-testid="pin-error-unpin">{t("team_unpin")}</button>
                </Clickable>
            )}
        </div>
    );
});
