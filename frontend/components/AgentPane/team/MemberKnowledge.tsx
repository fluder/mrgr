import { Icon } from "@/components/toolkit/Icon";
import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { unsavedGuard, useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import { AgentPaneStore } from "../store";
import { MemberReminders } from "./MemberReminders";
import { KbTransfer } from "./c.KbTransfer";
import type { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import type { KbEntryData } from "@/app_store/agent/KbEntry.generated";
import { t } from "@/i18n";
import "./s.team.css";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";

const KINDS = ["rule", "preference", "fact", "experience"] as const;

// Search: case-insensitive match in an entry's text, why, kind or id (with or without '#').
const matches = (e: KbEntryData, q: string) =>
    [e.text, e.why, e.kind, e.id, `#${e.id}`].some(s => (s ?? "").toLowerCase().includes(q));

// `text` with the parts matching the search marked.
function Highlight(props: { text: string; query: string }) {
    const { text, query } = props;
    if (!query) return <>{text}</>;
    const parts = text.split(new RegExp(`(${query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi"));
    return <>{parts.map((p, i) => i % 2 ? <mark key={i} className="member_knowledge__match">{p}</mark> : p)}</>;
}

const timeOf = (iso: string) => {
    const d = new Date(iso);
    return isNaN(d.getTime()) ? iso : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

// One member's own knowledge in this project (mrgr kb), and whether its agent's own memory is hidden.
export const MemberKnowledge = observer(function MemberKnowledge(props: { store: AgentPaneStore; member: ProjectMemberStore }) {
    const { store, member } = props;
    const team = store.team!;
    const id = member.member_id;
    const [kind, setKind] = React.useState<string>("rule");
    const [text, setText] = React.useState("");
    const [why, setWhy] = React.useState("");
    const [editing, setEditing] = React.useState<string | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    useUnsavedChanges(!!(text.trim() || why.trim()));
    const allEntries: KbEntryData[] = team.knowledge.filter(e => e.member === id);
    const [query, setQuery] = React.useState("");
    const q = query.trim().toLowerCase();
    // The entry being edited stays visible whatever the search says (its editor holds edits).
    const entries = q ? allEntries.filter(e => e.id === editing || matches(e, q)) : allEntries;
    // Opening another entry's editor (or cancelling) drops the open one's edits: ask first.
    const editEntry = (entryId: string | null) => unsavedGuard.guardLeave(() => setEditing(entryId));
    const run = async (fn: () => Promise<any>) => {
        setError(null);
        try { await fn(); } catch (e: any) { setError(e?.message ?? String(e)); }
    };
    const add = () => run(async () => {
        await team.ui_kb_add(id, text.trim(), kind, why.trim());
        setText(""); setWhy("");
    });
    const isolation = member.memory_isolation;
    return (
        <div className="member_knowledge" data-testid="member-knowledge">
            <div className="member_knowledge__heading">{t("team_knowledge")}</div>
            {isolation && (
                <div className={`member_knowledge__isolation member_knowledge__isolation--${isolation}`} data-testid="member-isolation">
                    {t(`team_isolation_${isolation}` as any)}
                </div>
            )}
            {isolation === "hidden" && member.memory_hidden.length > 0 && (
                <details className="member_knowledge__written" data-testid="member-memory-hidden">
                    <summary>{t("team_memory_hidden").replace("{n}", String(member.memory_hidden.length))}</summary>
                    <ul>{member.memory_hidden.map(p => <li key={p}><code>{p}</code></li>)}</ul>
                </details>
            )}
            <div className="member_knowledge__search">
                {allEntries.length > 0 && (
                    <>
                        <TextInput className="teams_settings__input member_knowledge__search_input" testId="kb-search"
                               placeholder={t("team_kb_search_placeholder")} value={query} onChange={setQuery} />
                        {q && <span className="member_knowledge__search_count" data-testid="kb-search-count">
                            {t("team_kb_search_count").replace("{n}", String(entries.length)).replace("{total}", String(allEntries.length))}
                        </span>}
                        {query && (
                            <Clickable onClick={() => setQuery("")}>
                                <button className="member_knowledge__search_clear" title={t("team_kb_search_clear")} data-testid="kb-search-clear"><Icon name="x" line /></button>
                            </Clickable>
                        )}
                    </>
                )}
                <KbTransfer key={id} team={team} member={member} />
            </div>
            {q && entries.length === 0 && <div className="member_chat__empty">{t("team_kb_search_none")}</div>}
            {KINDS.map(k => {
                const list = entries.filter(e => e.kind === k);
                if (!list.length) return null;
                return (
                    <div key={k} className="member_knowledge__group">
                        <div className="activity_bar__settings_section_title">{t(`team_kb_kind_${k}` as any)}</div>
                        {list.map(e => editing === e.id
                            ? <EntryEditor key={e.id} entry={e} onCancel={() => editEntry(null)}
                                           onSave={(k2, tx, w) => run(async () => { await team.ui_kb_update(id, e.id, tx, k2, w); setEditing(null); })} />
                            : (
                                <div key={e.id} className="member_knowledge__entry" data-testid={`kb-entry-${e.id}`}>
                                    <div className="member_knowledge__text">
                                        {e.pinned && <span className="member_knowledge__pinned" title={t("team_kb_pinned_hint")} data-testid={`kb-pinned-${e.id}`}><Icon name="pin" /> {t("team_kb_pinned")}</span>}
                                        <Highlight text={e.text} query={q} />
                                    </div>
                                    {e.why && <div className="member_knowledge__why">{t("team_kb_why")}: <Highlight text={e.why} query={q} /></div>}
                                    <div className="member_knowledge__meta">
                                        #{e.id} · {e.source === "user" ? t("team_kb_from_you") : t("team_kb_from_member").replace("{name}", member.name)} · {timeOf(e.updated_at)}
                                        <span className="member_view__spacer" />
                                        <Clickable onClick={() => editEntry(e.id)}><button className="teams_settings__link">{t("team_kb_edit")}</button></Clickable>
                                        <Clickable onClick={() => run(() => team.ui_kb_remove(id, e.id))}><button className="teams_settings__link teams_settings__link--danger" data-testid={`kb-remove-${e.id}`}>{t("team_kb_remove")}</button></Clickable>
                                    </div>
                                </div>
                            ))}
                    </div>
                );
            })}
            {allEntries.length === 0 && <div className="member_chat__empty">{t("team_kb_empty").replace("{name}", member.name)}</div>}
            <div className="activity_bar__settings_section_title">{t("team_kb_add")}</div>
            <div className="member_knowledge__form">
                <SelectInput className="teams_settings__select_input" testId="kb-new-kind" value={kind} onChange={v => setKind(v ?? "")}
                    options={KINDS.map(k => ({ value: k, title: t(`team_kb_kind_${k}` as any) }))} />
                <TextInput isTextArea rows={2} className="teams_settings__textarea" placeholder={t("team_kb_text_placeholder")} value={text}
                          onChange={setText} testId="kb-new-text" />
                <TextInput className="teams_settings__input" placeholder={t("team_kb_why_placeholder")} value={why} onChange={setWhy} />
                <Clickable onClick={add}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!text.trim()} data-testid="kb-new-save">{t("team_kb_save")}</button>
                </Clickable>
            </div>
            {error && <div className="teams_settings__error">{error}</div>}
            <MemberReminders team={team} member={member} />
        </div>
    );
});

function EntryEditor(props: { entry: KbEntryData; onSave: (kind: string, text: string, why: string) => void; onCancel: () => void }) {
    const [kind, setKind] = React.useState(props.entry.kind);
    const [text, setText] = React.useState(props.entry.text);
    const [why, setWhy] = React.useState(props.entry.why);
    useUnsavedChanges(kind !== props.entry.kind || text !== props.entry.text || why !== props.entry.why);
    return (
        <div className="member_knowledge__entry member_knowledge__form">
            <SelectInput className="teams_settings__select_input" value={kind} onChange={v => setKind(v ?? "")}
                options={KINDS.map(k => ({ value: k, title: t(`team_kb_kind_${k}` as any) }))} />
            <TextInput isTextArea rows={2} className="teams_settings__textarea" value={text} onChange={setText} />
            <TextInput className="teams_settings__input" placeholder={t("team_kb_why_placeholder")} value={why} onChange={setWhy} />
            <div className="teams_settings__actions">
                <span className="teams_settings__spacer" />
                <Clickable onClick={props.onCancel}><button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button></Clickable>
                <Clickable onClick={() => props.onSave(kind, text.trim(), why.trim())}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!text.trim()}>{t("team_kb_save")}</button>
                </Clickable>
            </div>
        </div>
    );
}
