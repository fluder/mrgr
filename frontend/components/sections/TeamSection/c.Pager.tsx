import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import { Icon } from "@/components/toolkit/Icon";

// Pages of a list that grows at its end, counted back from the newest item. The newest page follows new items;
// an older page keeps the items it shows.
export function usePages<T>(items: T[], size: number, resetKey: string) {
    // Where the open older page ends; null on the newest page.
    const [anchor, setAnchor] = React.useState<number | null>(null);
    React.useEffect(() => setAnchor(null), [resetKey]);
    const total = items.length;
    const end = anchor === null ? total : Math.min(anchor, total);
    const start = Math.max(0, end - size);
    return {
        shown: items.slice(start, end),
        start,
        end,
        total,
        paged: total > size,
        older: () => { if (start > 0) setAnchor(start); },
        newer: () => setAnchor(end + size < total ? end + size : null),
    };
}

export function Pager(props: { pages: ReturnType<typeof usePages>; testId: string }) {
    const { start, end, total, older, newer } = props.pages;
    return (
        <div className="task_detail__section_title">
            <span className="task_detail__pager" data-testid={props.testId}>
                <Clickable onClick={older}>
                    <button className="task_detail__page_btn" disabled={start === 0}><Icon name="chevron-left" line /> {t("team_task_older")}</button>
                </Clickable>
                <span>{t("team_task_page").replace("{from}", String(start + 1)).replace("{to}", String(end)).replace("{n}", String(total))}</span>
                <Clickable onClick={newer}>
                    <button className="task_detail__page_btn" disabled={end === total}>{t("team_task_newer")} <Icon name="chevron-right" line /></button>
                </Clickable>
            </span>
        </div>
    );
}
