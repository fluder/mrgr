import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import type { ProjectTeamStore } from "@/app_store/agent";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import { t } from "@/i18n";
import { taskHistoryStore } from "./task_history_store";

// How far above the screen the top of the history is when the older page is asked for.
const NEAR = 400;

// Stands above the loaded history while there are older entries: reads them when the user scrolls up
// to it, or on a click. Either way what is being read stays where it is.
export const OlderHistory = observer(function OlderHistory(props: { team: ProjectTeamStore; task: TeamTaskData }) {
    const { team, task } = props;
    const ref = React.useRef<HTMLDivElement>(null);
    // The first entry on screen below this row and where it was before the older ones came.
    const anchor = React.useRef<{ node: Element; top: number } | null>(null);
    const start = taskHistoryStore.start(task);
    React.useLayoutEffect(() => {
        const kept = anchor.current;
        const scroller = ref.current?.closest(".team_section__main");
        anchor.current = null;
        if (kept && scroller && kept.node.isConnected) scroller.scrollTop += kept.node.getBoundingClientRect().top - kept.top;
    }, [start]);
    const loadOlder = React.useCallback(() => taskHistoryStore.loadOlder(team, task, () => {
        const row = ref.current;
        const scroller = row?.closest(".team_section__main");
        if (!row || !scroller) return;
        const { top, bottom } = scroller.getBoundingClientRect();
        // What stands above this row (the description) does not move and cannot hold the place.
        const node = [...scroller.querySelectorAll(".task_detail__entry, .task_detail__comment")].find(n => {
            const box = n.getBoundingClientRect();
            return row.compareDocumentPosition(n) & Node.DOCUMENT_POSITION_FOLLOWING
                && box.height > 0 && box.bottom > top && box.top < bottom;
        });
        anchor.current = node ? { node, top: node.getBoundingClientRect().top } : null;
    }), [team, task]);
    React.useEffect(() => {
        const scroller = ref.current?.closest(".team_section__main");
        if (!scroller) return;
        const ask = () => {
            const row = ref.current;
            if (row && row.getBoundingClientRect().bottom > scroller.getBoundingClientRect().top - NEAR) {
                loadOlder();
            }
        };
        let last = scroller.scrollTop;
        const onScroll = () => {
            if (scroller.scrollTop < last) ask();
            last = scroller.scrollTop;
        };
        // At the very top of the page scrolling up fires no scroll event.
        const onWheel = (e: Event) => { if ((e as WheelEvent).deltaY < 0 && scroller.scrollTop === 0) ask(); };
        scroller.addEventListener("scroll", onScroll, { passive: true });
        scroller.addEventListener("wheel", onWheel, { passive: true });
        return () => {
            scroller.removeEventListener("scroll", onScroll);
            scroller.removeEventListener("wheel", onWheel);
        };
    }, [loadOlder]);
    // The row stays (hidden) once there is nothing older: it is where the listeners find the scroller.
    return (
        <div ref={ref} className="task_detail__older" hidden={!start} data-testid="task-history-older">
            <Clickable onClick={loadOlder}>
                <button className="teams_settings__link"><Icon name="chevron-left" line /> {t("team_task_older")}</button>
            </Clickable>
        </div>
    );
});
