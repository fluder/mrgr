import React from "react";
import { observer } from "mobx-react-lite";
import type { ProjectMemberStore } from "@/app_store/agent";
import { t } from "@/i18n";
import { isWaiting, memberStateLabel, useMinute, waitingLabel, waitingTitle } from "./member";

// A member's state text; an idle member waiting for a timed reminder says when it fires ("idle · reminder in 12 min").
// While `paused` says so (a hidden list) the last render stays and the member isn't read.
export const MemberState = observer(function MemberState(props: { member: ProjectMemberStore; className: string; suffix?: string; paused?: () => boolean }) {
    const { member, className, suffix = "", paused } = props;
    const minute = useMinute();
    const rendered = React.useRef<React.ReactElement | null>(null);
    if (paused?.() && rendered.current) return rendered.current;
    const waiting = waitingLabel(member, minute);
    const text = memberStateLabel(member) + (waiting ? ` · ${waiting}` : "") + suffix;
    return rendered.current = <span className={className} title={waitingTitle(member, minute) || text}>{text}</span>;
});

// The mark on a member's agent pane tab: the spinner while working, a slow dim one while waiting for a reminder.
export const MemberTabMark = observer(function MemberTabMark(props: { member: ProjectMemberStore; doerTask?: string | null }) {
    const { member, doerTask } = props;
    const minute = useMinute();
    // Working = the talker's turn or a running doer item.
    const talker = member.state === "working";
    if (talker || doerTask) {
        const title = [talker && t("team_working_talker"), doerTask && `${t("team_working_doer")}: #${doerTask}`].filter(Boolean).join(" · ");
        return <span className="agent_pane__tab_spinner" title={title} />;
    }
    if (!isWaiting(member)) return null;
    return <span className="agent_pane__tab_spinner agent_pane__tab_spinner--waiting" title={waitingTitle(member, minute)} />;
});
