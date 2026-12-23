import React from "react";
import type { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import type { KbChangeData } from "@/app_store/agent/KbChange.generated";
import type { ReminderChangeData } from "@/app_store/agent/ReminderChange.generated";
import { t } from "@/i18n";
import { Clickable } from "@/components/toolkit/Clickable";
import { KeepPlaceContext } from "@/components/toolkit/VirtualList";

type Members = ReadonlyArray<{ member_id: string; name: string }>;
type Row = [label: string, value: string | number];

const dateTime = (iso: string) => {
    const d = new Date(iso);
    return isNaN(d.getTime()) ? iso : d.toLocaleString([], { year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};
const yesNo = (v: boolean) => t(v ? "team_notice_details_yes" : "team_notice_details_no");
const actionName = (action: string) => t(`team_notice_action_${action.replace(" ", "_")}` as any);
const nameOf = (members: Members, by: string) =>
    by === "user" ? t("team_you") : members.find(m => m.member_id === by)?.name ?? by;

const changeRows = (change: KbChangeData | ReminderChangeData, at: string, members: Members): Row[] => [
    [t("team_notice_details_action"), actionName(change.action)],
    [t("team_notice_details_by"), nameOf(members, change.by)],
    [t("team_notice_details_time"), dateTime(at)],
];

const kbRows = ({ entry: e }: KbChangeData, members: Members): Row[] => [
    [t("team_notice_details_id"), `#${e.id}`],
    [t("team_notice_details_member"), nameOf(members, e.member)],
    [t("team_notice_details_kind"), e.kind],
    [t("team_notice_details_tags"), e.tags.join(", ")],
    [t("team_notice_details_why"), e.why],
    [t("team_notice_details_from_user"), yesNo(e.source === "user")],
    [t("team_notice_details_author"), nameOf(members, e.source || e.member)],  // "" = the member's own work
    [t("team_notice_details_source_message"), e.source_message ?? ""],
    [t("team_notice_details_scope"), e.space],
    [t("team_notice_details_pinned"), yesNo(e.pinned)],
    [t("team_notice_details_created"), dateTime(e.created_at)],
    [t("team_notice_details_updated"), dateTime(e.updated_at)],
];

const reminderRows = (r: ReminderChangeData): Row[] => r.type === "event"
    ? [
        [t("team_notice_details_type"), t("team_notice_type_event")],
        [t("team_notice_details_event"), r.event],
        [t("team_notice_details_version"), r.version],
    ]
    : [
        [t("team_notice_details_type"), t("team_notice_type_timed")],
        [t("team_notice_details_id"), `#${r.id}`],
        [t("team_notice_details_schedule"), r.schedule],
        ...(r.action === "removed" ? [] : [  // a removed reminder has no state or next run
            [t("team_notice_details_state"), t(r.on ? "team_notice_state_on" : "team_notice_state_off")],
            [t("team_notice_details_next"), r.next_at && dateTime(r.next_at)],
        ] as Row[]),
    ];

export function NoticeChevron({ open }: { open: boolean }) {
    return <svg className={`member_view__notice_chevron${open ? " member_view__notice_chevron--open" : ""}`} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M9 6l6 6-6 6" /></svg>;
}

// The fields of a knowledge or reminder change line, under a "Details" row; nothing for lines recorded without them.
export function NoticeDetails(props: { message: TeamMessageData; members: Members; open: boolean; toggle: () => void }) {
    const { message: m, members, open, toggle } = props;
    const keepPlace = React.useContext(KeepPlaceContext);
    const onToggle = () => {
        if (!open) keepPlace();
        toggle();
    };
    const rows = m.kb ? [...changeRows(m.kb, m.at, members), ...kbRows(m.kb, members)]
        : m.reminder ? [...changeRows(m.reminder, m.at, members), ...reminderRows(m.reminder)]
        : null;
    if (!rows) return null;
    return (
        <>
            <div className="agent_pane__item_label member_view__details_head">
                <Clickable onClick={onToggle}>
                    <button className="member_view__notice" aria-expanded={open} data-testid="notice-details-toggle">
                        <NoticeChevron open={open} />
                        <span className="member_view__sender">{t("team_notice_details_toggle")}</span>
                    </button>
                </Clickable>
            </div>
            {open && (
                <div className="agent_pane__item_content">
                    <dl className="member_view__details" data-testid="notice-details">
                        {rows.map(([label, value]) => (
                            <React.Fragment key={label}>
                                <dt>{label}</dt>
                                <dd>{value === "" ? "—" : value}</dd>
                            </React.Fragment>
                        ))}
                    </dl>
                </div>
            )}
        </>
    );
}
