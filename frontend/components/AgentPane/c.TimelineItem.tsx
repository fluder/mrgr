import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Markdown as MarkdownView } from "@/components/toolkit/Markdown";
import { PromptEventStore } from "@/app_store/agent/PromptEvent.generated";
import { ToolUse } from "./widgets";
import { ComposedPrompt, UserMrgrAdded } from "./c.MrgrAdded";
import { AttachmentList } from "./attachments";
import { SentContext } from "./c.ContextChips";
import { t } from "@/i18n";
import { UserText } from "./c.UserText";
import { ErrorBoundary } from "@/components/toolkit/ErrorBoundary";

// Shared by the agent tab and a team member's tab: same timeline, same rows.

// A list's follow-output hook may fire only when the item count changes. A capped history
// swaps the oldest item for the new one, so the count stays and nothing follows:
// call `follow` whenever the last item changes as well.
export function useFollowLastItem(lastEventId: string | undefined, follow: () => void) {
    const prev = React.useRef(lastEventId);
    React.useEffect(() => {
        if (lastEventId === prev.current) return;
        prev.current = lastEventId;
        follow();
    }, [lastEventId]);
}

export const itemCssClass = (type: string) => {
    if (type === "text") return "assistant";
    if (type === "tool_use") return "action";
    return type;
};

// Time of a row: HH:MM, the full date and time on hover.
function ItemTime(props: { iso: string }) {
    const d = new Date(props.iso);
    if (isNaN(d.getTime())) return null;
    return (
        <time className="agent_pane__item_time" dateTime={props.iso} title={d.toLocaleString()}>
            {d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
        </time>
    );
}

// A row of the timeline: label (and time, if given) on top, content below (classes from s.agent_pane.css).
export function TimelineRow(props: { index: number; kind: string; label: React.ReactNode; time?: string; children: React.ReactNode }) {
    return (
        <div data-item-index={props.index} className={`agent_pane__item agent_pane__item--${props.kind}`}>
            <div className="agent_pane__item_label">{props.label}{props.time && <ItemTime iso={props.time} />}</div>
            {props.children}
        </div>
    );
}

export const Markdown = React.memo(function Markdown(props: { text: string }) {
    return (
        <div className="agent_pane__item_content">
            <MarkdownView text={props.text} />
        </div>
    );
});

// One prompt event of an agent session; showTime: with the event's time in its label.
type TimelineItemProps = {
    index: number;
    item: PromptEventStore;
    showTime?: boolean;
    isExpanded: boolean;
    toggleExpanded: (index: number) => void;
    onOpenInCode: (path: string) => void;
    onOpenInReview: (path: string) => void;
    onLogin?: () => void;
};

// The item's fields are mutated in place while a turn streams (observable fields of one store object), so every
// component under a row that reads an item field is an observer: a streaming row re-renders alone, by mobx. The
// props compare ignores the callbacks (new closures on every render of the owner, same meaning for the same row);
// what the row shows follows from the item, its index, the expanded flag, showTime and whether a login action exists.
const sameRow = (a: TimelineItemProps, b: TimelineItemProps) =>
    a.item === b.item && a.index === b.index && a.isExpanded === b.isExpanded && a.showTime === b.showTime && !!a.onLogin === !!b.onLogin;

export const TimelineItem = React.memo(observer(function TimelineItem(props: TimelineItemProps) {
    const { index, item } = props;
    return (
        <ErrorBoundary
            resetKey={item.event_id}
            fallback={() => (
                <TimelineRow index={index} kind="error" label={item.type}>
                    <div className="agent_pane__item_content agent_pane__error">⚠ This item could not be displayed.</div>
                </TimelineRow>
            )}
        >
            <TimelineItemBody {...props} />
        </ErrorBoundary>
    );
}), sameRow);

const TimelineItemBody = observer(function TimelineItemBody(props: TimelineItemProps) {
    const { index, item } = props;
    return (
        <TimelineRow index={index} kind={item.composed ? "mrgr" : itemCssClass(item.type)} label={item.composed ? "mrgr" : item.type} time={props.showTime ? item.event_datetime : undefined}>
            {item.type === "log" ? (
                <div className="agent_pane__item_content agent_pane__log">
                    <span className="agent_pane__log_source">{item.source}</span>
                    <span className="agent_pane__log_path">{item.path}</span>
                </div>
            ) : item.type === "text" ? (
                <Markdown text={item.content} />
            ) : item.type === "tool_use" ? (
                <ToolUse
                    item={item}
                    index={index}
                    isExpanded={props.isExpanded}
                    toggleExpanded={props.toggleExpanded}
                    onOpenInCode={props.onOpenInCode}
                    onOpenInReview={props.onOpenInReview}
                />
            ) : item.type === "error" ? (
                <div className="agent_pane__item_content agent_pane__error">
                    <pre className="agent_pane__item_pre">{item.content}</pre>
                    {item.auth_required && props.onLogin && (
                        <Clickable onClick={props.onLogin}>
                            <button className="agent_pane__login_link">{t("agents_settings_authenticate")}</button>
                        </Clickable>
                    )}
                </div>
            ) : item.type === "user" && item.composed ? (<>
                <ComposedPrompt item={item} isExpanded={props.isExpanded} toggle={() => props.toggleExpanded(index)} />
                <UserMrgrAdded item={item} />
            </>) : item.type === "user" ? (<>
                {item.content && (
                    <UserText text={item.content} isExpanded={props.isExpanded} toggle={() => props.toggleExpanded(index)} />
                )}
                <SentContext files={item.context_files} refs={item.context_refs} />
                <AttachmentList items={item.attachments} />
                <UserMrgrAdded item={item} />
            </>) : null}
        </TimelineRow>
    );
});
