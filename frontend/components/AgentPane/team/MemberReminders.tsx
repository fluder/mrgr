import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { unsavedGuard, useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import type { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import type { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import { t } from "@/i18n";
import "./s.team.css";

import type { ReminderData } from "@/app_store/agent/Reminder.generated";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";

// One entry of ui_reminder_history (newest first; a deletion has text "").
interface ReminderVersion { version: number; text: string; updated_by: string; updated_at: string }

// Backend refuses longer notes ("compact it"); the counter only warns early.
const TEXT_LIMIT = 500;

const timeOf = (iso: string) => {
    const d = new Date(iso);
    return isNaN(d.getTime()) ? iso : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

const errorText = (e: any) => e?.message ?? String(e);

function useRun() {
    const [error, setError] = React.useState<string | null>(null);
    const run = async (fn: () => Promise<any>) => {
        setError(null);
        try { await fn(); return true; } catch (e: any) { setError(errorText(e)); return false; }
    };
    return { error, run };
}

interface Ctx { team: ProjectTeamStore; member: ProjectMemberStore }

const authorOf = (ctx: Ctx, by: string) => {
    if (by === "user") return t("team_kb_from_you");
    const name = ctx.team.members.find(m => m.member_id === by)?.name ?? by;
    return t("team_kb_from_member").replace("{name}", name);
};

// One member's per-event reminders (mrgr reminder): one short note per event, with history.
export const MemberReminders = observer(function MemberReminders(props: Ctx) {
    const { team, member } = props;
    const list = team.reminders
        .filter(r => r.member === member.member_id)
        .slice().sort((a, b) => a.event.localeCompare(b.event));
    return (
        <div className="member_reminders" data-testid="member-reminders">
            <div className="activity_bar__settings_section_title">{t("team_rem_title")}</div>
            <div className="member_reminders__hint">{t("team_rem_hint").replace("{name}", member.name)}</div>
            {list.map(r => <ReminderRow key={r.event} ctx={props} reminder={r} />)}
            {list.length === 0 && <div className="member_chat__empty">{t("team_rem_empty").replace("{name}", member.name)}</div>}
            <ReminderAdd ctx={props} taken={list.map(r => r.event)} />
        </div>
    );
});

const ReminderRow = observer(function ReminderRow(props: { ctx: Ctx; reminder: ReminderData }) {
    const { ctx, reminder: r } = props;
    const id = ctx.member.member_id;
    const { error, run } = useRun();
    const [draft, setDraft] = React.useState<string | null>(null);   // null = not editing
    const [base, setBase] = React.useState(r.version);              // version the draft was started from
    const [history, setHistory] = React.useState<ReminderVersion[] | null>(null);

    const loadHistory = () => run(async () => setHistory(await ctx.team.ui_reminder_history(id, r.event)));
    const startEdit = () => { setDraft(r.text); setBase(r.version); };
    const save = () => run(async () => {
        await ctx.team.ui_reminder_set(id, r.event, draft!.trim(), base);
        setDraft(null);
        if (history) await loadHistory();
    });
    const restore = (v: number) => run(async () => {
        await ctx.team.ui_reminder_restore(id, r.event, v, r.version);
        await loadHistory();
    });
    // The note changed while it was being edited: show the current text, never overwrite it silently.
    const conflict = draft !== null && r.version !== base;
    useUnsavedChanges(draft !== null && draft !== r.text);

    return (
        <div className="member_knowledge__entry" data-testid={`reminder-${r.event}`}>
            <div className="member_reminders__event">{r.event}</div>
            {draft === null
                ? <div className="member_knowledge__text">{r.text}</div>
                : (
                    <div className="member_knowledge__form">
                        {conflict && (
                            <div className="member_reminders__conflict" data-testid="reminder-conflict">
                                <div>{t("team_rem_conflict").replace("{v}", String(r.version)).replace("{by}", authorOf(ctx, r.updated_by))}</div>
                                <div className="member_knowledge__text">{r.text}</div>
                                <div className="teams_settings__actions teams_settings__actions--left">
                                    <Clickable onClick={() => setBase(r.version)}><button className="teams_settings__link">{t("team_rem_keep_mine")}</button></Clickable>
                                    <Clickable onClick={startEdit}><button className="teams_settings__link">{t("team_rem_take_current")}</button></Clickable>
                                </div>
                            </div>
                        )}
                        <ReminderText value={draft} onChange={setDraft} />
                        <div className="teams_settings__actions">
                            <span className="teams_settings__spacer" />
                            <Clickable onClick={() => unsavedGuard.guardLeave(() => setDraft(null))}><button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button></Clickable>
                            <Clickable onClick={save}>
                                <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={conflict || !draft.trim()} data-testid="reminder-save">{t("team_kb_save")}</button>
                            </Clickable>
                        </div>
                    </div>
                )}
            <div className="member_knowledge__meta">
                v{r.version} · {authorOf(ctx, r.updated_by)} · {timeOf(r.updated_at)}
                <span className="member_view__spacer" />
                {draft === null && <Clickable onClick={startEdit}><button className="teams_settings__link">{t("team_kb_edit")}</button></Clickable>}
                <Clickable onClick={() => history ? setHistory(null) : loadHistory()}>
                    <button className="teams_settings__link" data-testid={`reminder-history-${r.event}`}>{t("team_rem_history")}</button>
                </Clickable>
                <Clickable onClick={() => run(() => ctx.team.ui_reminder_delete(id, r.event, r.version))}>
                    <button className="teams_settings__link teams_settings__link--danger" data-testid={`reminder-remove-${r.event}`}>{t("team_kb_remove")}</button>
                </Clickable>
            </div>
            {history && (
                <div className="member_reminders__history">
                    {history.map(h => (
                        <div key={h.version} className="member_reminders__version">
                            <div className="member_knowledge__meta">
                                v{h.version} · {authorOf(ctx, h.updated_by)} · {timeOf(h.updated_at)}
                                <span className="member_view__spacer" />
                                {h.version === r.version
                                    ? <span>{t("team_rem_current")}</span>
                                    : h.text && <Clickable onClick={() => restore(h.version)}><button className="teams_settings__link">{t("team_rem_restore")}</button></Clickable>}
                            </div>
                            <div className={h.text ? "member_knowledge__text" : "member_reminders__deleted"}>{h.text || t("team_rem_deleted")}</div>
                        </div>
                    ))}
                </div>
            )}
            {error && <div className="teams_settings__error">{error}</div>}
        </div>
    );
});

function ReminderAdd(props: { ctx: Ctx; taken: string[] }) {
    const { ctx, taken } = props;
    const { error, run } = useRun();
    const [events, setEvents] = React.useState<string[]>([]);
    const [event, setEvent] = React.useState("");
    const [text, setText] = React.useState("");
    useUnsavedChanges(!!text.trim());
    React.useEffect(() => { run(async () => setEvents(await ctx.team.ui_reminder_events())); }, [ctx.team]);
    const free = events.filter(e => !taken.includes(e));
    const chosen = free.includes(event) ? event : free[0] ?? "";
    if (!free.length && !error) return null;
    const add = () => run(async () => {
        await ctx.team.ui_reminder_set(ctx.member.member_id, chosen, text.trim(), 0);
        setText("");
    });
    return (
        <>
            <div className="activity_bar__settings_section_title">{t("team_rem_add")}</div>
            <div className="member_knowledge__form">
                <SelectInput className="teams_settings__select_input" testId="reminder-new-event" value={chosen} onChange={v => setEvent(v ?? "")}
                    options={free.map(e => ({ value: e, title: e }))} />
                <ReminderText value={text} onChange={setText} placeholder={t("team_rem_text_placeholder")} />
                <Clickable onClick={add}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!chosen || !text.trim()} data-testid="reminder-new-save">{t("team_kb_save")}</button>
                </Clickable>
            </div>
            {error && <div className="teams_settings__error">{error}</div>}
        </>
    );
}

function ReminderText(props: { value: string; onChange: (v: string) => void; placeholder?: string }) {
    const over = props.value.trim().length > TEXT_LIMIT;
    return (
        <>
            <TextInput isTextArea rows={3} className="teams_settings__textarea" placeholder={props.placeholder} value={props.value}
                      onChange={props.onChange} />
            <div className={`member_reminders__count${over ? " member_reminders__count--over" : ""}`}>
                {props.value.trim().length}/{TEXT_LIMIT}
            </div>
        </>
    );
}
