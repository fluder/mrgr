import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import { pinToBottom } from "@/components/toolkit/VirtualList";
import { NoticeChevron } from "./c.NoticeDetails";
import type { LineGroup } from "./lineGroups";

// The "N more" row of a group of knowledge / reminder lines: shows the folded lines, a second click folds them.
export const MoreLines = observer(function MoreLines({ group }: { group: LineGroup }) {
    const row = React.useRef<HTMLDivElement>(null);
    const pin = React.useRef<MutationObserver | null>(null);
    React.useEffect(() => () => pin.current?.disconnect(), []);
    // Opened at the bottom: the list grows only once it has measured the lines, and its own size observer then runs
    // a frame late (new lines painted below the view, then a scroll). The height change itself is seen before the
    // paint: go to the bottom there.
    const onToggle = () => {
        const scroller = row.current?.closest<HTMLElement>(".agent_pane__timeline");
        const content = scroller?.firstElementChild as HTMLElement | null | undefined;
        pin.current?.disconnect();
        if (!group.open && scroller && content && scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop <= 4) {
            const height = content.style.height;
            pin.current = new MutationObserver(() => {
                if (content.style.height === height) return;  // the list also sets other styles on it
                pin.current?.disconnect();
                pinToBottom(scroller);
            });
            pin.current.observe(content, { attributes: true, attributeFilter: ["style"] });
        }
        group.toggle();
    };
    return (
        <div ref={row} className="agent_pane__item agent_pane__item--result member_view__more">
            <div className="agent_pane__item_label">
                <span className="member_view__label">
                    <Clickable onClick={onToggle}>
                        <button className="member_view__notice" aria-expanded={group.open} data-testid="notice-more-toggle">
                            <NoticeChevron open={group.open} />
                            <span className="member_view__sender">{t("team_notice_more").replace("{n}", String(group.more))}</span>
                        </button>
                    </Clickable>
                    {/* the lines' react button, unseen: the row is as tall as a line */}
                    <span className="react_button member_view__more_strut" aria-hidden><svg /></span>
                </span>
            </div>
        </div>
    );});
