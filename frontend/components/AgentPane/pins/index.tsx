import React from "react";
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

// The bar comes and goes above the list, which gets lower or higher at its top: a list that was scrolled up is moved by
// as much, so its text stays where it is. A list at its end stays there by itself.
function useStillList(bar: React.RefObject<HTMLDivElement>) {
    React.useLayoutEffect(() => {
        const el = bar.current!;
        const height = el.offsetHeight;
        const move = (by: number) => {
            const scroller = el.parentElement?.querySelector<HTMLElement>(".virtual_list__host:not([data-following]) > .virtual_list__scroller");
            if (scroller && scroller.scrollTop > 0) scroller.scrollTop += by;
        };
        move(height);
        return () => move(-height);
    }, []);
}

// The line over a chat with one of its pinned messages; `index` counts from the newest.
export function PinBar(props: { loading: boolean; text: string; index: number; total: number; onPress: () => void; onUnpin: () => void }) {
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
            <Clickable onClick={props.onUnpin}>
                <button type="button" className="pin_bar__unpin" title={t("team_unpin")} aria-label={t("team_unpin")} data-testid="pin-bar-unpin">
                    <Icon name="x" />
                </button>
            </Clickable>
        </div>
    );
}

// The entry of a message's menu.
export function PinMenuEntry(props: { pinned: boolean }) {
    return (
        <span className="pin_entry" data-testid="pin-entry">
            <Icon name={props.pinned ? "pushpinOff" : "pushpin"} />
            {t(props.pinned ? "team_unpin" : "team_pin")}
        </span>
    );
}

// Beside the time of a pinned message.
export function PinnedMark() {
    return <span className="pinned_mark" title={t("team_pinned")} data-testid="pinned-mark"><Icon name="pushpin" /></span>;
}
