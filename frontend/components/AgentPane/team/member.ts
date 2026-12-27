import React from "react";
import type { ProjectMemberStore } from "@/app_store/agent";
import { t } from "@/i18n";

// The member as a whole: off | working | idle | error. Working = its talker's turn OR a running doer item
// (doer_task); member.state stays the talker's own state. Same rule as ProjectTeam.member_state.
export function memberState(member: ProjectMemberStore): string {
    if (!member.on || member.state === "off") return "off";
    if (member.state === "working" || member.doer_task) return "working";
    return member.state;
}

// A member's state as shown in the team list and on the board.
export function memberStateLabel(member: ProjectMemberStore): string {
    if (!member.on) return t("team_state_off_here");
    switch (memberState(member)) {
        case "working": return t("team_state_working");
        case "off": return t("team_state_off");
        case "error": return t("team_state_error");
        default: return t("team_state_idle");
    }
}

const MINUTE_MS = 60_000;

// The current minute: views that show a countdown re-render once a minute, not every second.
export function useMinute(): number {
    const minute = () => Math.floor(Date.now() / MINUTE_MS);
    const [now, setNow] = React.useState(minute);
    React.useEffect(() => {
        const timer = window.setInterval(() => setNow(minute()), 10_000);
        return () => window.clearInterval(timer);
    }, []);
    return now;
}

// An idle member that waits for its next timed reminder (mrgr reminder in/at/every); a working one doesn't.
export function isWaiting(member: ProjectMemberStore): boolean {
    return memberState(member) === "idle" && !!member.next_reminder_at;
}

// "reminder in 12 min" / "reminder at 14:30" (a later day adds the weekday); "" when not waiting.
export function waitingLabel(member: ProjectMemberStore, minute: number): string {
    if (!isWaiting(member)) return "";
    const at = new Date(member.next_reminder_at);
    const left = Math.max(1, Math.ceil(at.getTime() / MINUTE_MS - minute));
    if (left < 60) return t("team_reminder_in").replace("{n}", String(left));
    const sameDay = at.toDateString() === new Date(minute * MINUTE_MS).toDateString();
    const when = at.toLocaleString([], sameDay ? { hour: "2-digit", minute: "2-digit" } : { weekday: "short", hour: "2-digit", minute: "2-digit" });
    return t("team_reminder_at").replace("{time}", when);
}

// Tooltip: the label and the first characters of the reminder's text.
export function waitingTitle(member: ProjectMemberStore, minute: number): string {
    const label = waitingLabel(member, minute);
    return label && `${label}: ${member.next_reminder_text}`;
}

// Work that waits (queued or held) on a paused task can not start: the board's Queue and the team panel leave it out.
export const waitsOnPause = (state: string, task: { paused?: unknown } | undefined) => state !== "running" && !!task?.paused;
