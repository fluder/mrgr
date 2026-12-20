import React from "react";
import { observer } from "mobx-react-lite";

// The agent-pane tab ring on a Talker/Doer button and on a regular session tab: each server tick (thinking_dots changes) turns it one step, so it moves only while events arrive; idle = the same ring, all gray.
export const ActivityRing = observer(function ActivityRing(props: { session: { thinking_dots: number } | null | undefined }) {
    const dots = props.session?.thinking_dots ?? 0;
    const ticks = React.useRef(0);
    const last = React.useRef(0);
    if (dots !== last.current) {
        if (dots > 0) ticks.current++;
        last.current = dots;
    }
    if (dots <= 0) return <span className="agent_pane__tab_spinner agent_pane__tab_spinner--ticked agent_pane__tab_spinner--idle" />;
    return <span className="agent_pane__tab_spinner agent_pane__tab_spinner--ticked" style={{ transform: `rotate(${ticks.current * 90}deg)` }} />;
});
