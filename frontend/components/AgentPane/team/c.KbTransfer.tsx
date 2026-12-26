import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import type { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import type { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import { Clickable } from "@/components/toolkit/Clickable";
import { Dialog } from "@/components/toolkit/Dialog";
import { Icon } from "@/components/toolkit/Icon";
import { KB_FILE_ACCEPT, readKbFile } from "@/utils/kb_file";
import { t } from "@/i18n";
import "./s.kb_transfer.css";

interface FileEntry { kind: string; text: string; why: string; pinned: boolean }
interface FileTimer { every: string; text: string; enabled: boolean }
interface Part { now: number; new: number; same: number; different: number; removed: number; not_taken: string[] }
// The answer of ui_kb_import_check.
interface Check {
    name: string; state: string; knowledge: Part; reminders: Part;
    new_entries: FileEntry[]; new_events: Record<string, string>; new_timed: FileTimer[];
    removed_entries: FileEntry[]; removed_events: Record<string, string>; removed_timed: FileTimer[];
}
type Mode = "add" | "replace";

const errorText = (e: any) => e?.message ?? String(e);

// "1 entry", "3 reminders": the plural form of the UI's language.
function counted(n: number, noun: "entries" | "reminders"): string {
    const lang = appStore.settings.currentSettings?.language ?? "en";
    const cat = new Intl.PluralRules(lang === "ua" ? "uk" : lang).select(n);
    const form = cat === "one" || cat === "few" ? cat : "many";
    return t(`kb_count_${noun}_${form}` as any).replace("{n}", String(n));
}

const both = (entries: number, reminders: number) =>
    t("kb_and").replace("{a}", counted(entries, "entries")).replace("{b}", counted(reminders, "reminders"));

const fileNameFor = (member: string) =>
    `${member.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "-").replace(/^-+|-+$/g, "") || "member"}-knowledge.yaml`;

function download(name: string, text: string) {
    const url = URL.createObjectURL(new Blob([text], { type: "application/yaml" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
}

// The Export / Import links of a member's knowledge view and their dialogs.
export const KbTransfer = observer(function KbTransfer(props: { team: ProjectTeamStore; member: ProjectMemberStore }) {
    const { team, member } = props;
    const id = member.member_id;
    const input = React.useRef<HTMLInputElement>(null);
    const [exporting, setExporting] = React.useState(false);
    const [picked, setPicked] = React.useState<{ file: File; n: number } | null>(null);
    // Timed reminders are not in the team store: asked, so that a member with only those can export too.
    const [timers, setTimers] = React.useState(0);
    React.useEffect(() => {
        let live = true;
        team.timer_list(id).then((l: any[]) => { if (live) setTimers(l.length); }, () => {});
        return () => { live = false; };
    }, [team, id, picked]);
    const hasAny = timers > 0 || team.knowledge.some(e => e.member === id) || team.reminders.some(r => r.member === id);
    const choose = () => input.current?.click();
    return (
        <span className="member_knowledge__transfer">
            {hasAny && <Clickable onClick={() => setExporting(true)}><button className="teams_settings__link" data-testid="kb-export">{t("kb_export")}</button></Clickable>}
            <Clickable onClick={choose}><button className="teams_settings__link" data-testid="kb-import">{t("kb_import")}</button></Clickable>
            <input ref={input} type="file" accept={KB_FILE_ACCEPT} hidden data-testid="kb-import-file" onChange={e => {
                const file = e.target.files?.[0];
                if (file) setPicked(p => ({ file, n: (p?.n ?? 0) + 1 }));
                e.target.value = "";
            }} />
            {exporting && <ExportDialog team={team} member={member} onClose={() => setExporting(false)} />}
            {picked && <ImportDialog key={picked.n} team={team} member={member} file={picked.file} onChooseAnother={choose} onClose={() => setPicked(null)} />}
        </span>
    );
});

function ExportDialog(props: { team: ProjectTeamStore; member: ProjectMemberStore; onClose: () => void }) {
    const { team, member } = props;
    const [data, setData] = React.useState<{ text: string; leftOut: string[]; entries: number; reminders: number } | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    React.useEffect(() => {
        let live = true;
        (async () => {
            const out = await team.ui_kb_export(member.member_id);
            // The file checked against its own member: what is "already there" is what the file holds.
            const check: Check = await team.ui_kb_import_check(member.member_id, out.text, "add");
            if (live) setData({
                text: out.text, leftOut: out.left_out,
                entries: check.knowledge.same + check.knowledge.different, reminders: check.reminders.same + check.reminders.different,
            });
        })().catch(e => { if (live) setError(errorText(e)); });
        return () => { live = false; };
    }, []);
    const name = fileNameFor(member.name);
    const [before, after] = t("kb_export_goes").split("{file}");
    return (
        <Dialog onTop title={t("kb_export_title").replace("{name}", member.name)} onClose={props.onClose}>
            <div className="kb_dialog" data-testid="kb-export-dialog">
                <div className="kb_dialog__scroll">
                    {!data && !error && <div className="teams_settings__hint">{t("kb_loading")}</div>}
                    {data && <div className="teams_settings__hint">{before.replace("{what}", both(data.entries, data.reminders))}<b>{name}</b>{after}</div>}
                    {error ? <div className="teams_settings__error">{error}</div> : <div className="teams_settings__error">{t("kb_export_warning")}</div>}
                    {!!data?.leftOut.length && (
                        <>
                            <div className="activity_bar__settings_section_title">{t("kb_left_out")}</div>
                            <div className="kb_dialog__lines">{data.leftOut.map((l, i) => <div key={i}>{l}</div>)}</div>
                        </>
                    )}
                </div>
                <div className="activity_bar__dialog_actions">
                    <Clickable onClick={props.onClose}><button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button></Clickable>
                    <Clickable onClick={() => { if (data) { download(name, data.text); props.onClose(); } }}>
                        <button data-dialog-button="main" className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!data} data-testid="kb-export-download">{t("kb_download")}</button>
                    </Clickable>
                </div>
            </div>
        </Dialog>
    );
}

// A picked file: refused, or (only for a member that has something) add / replace, then what comes in, then saved.
function ImportDialog(props: { team: ProjectTeamStore; member: ProjectMemberStore; file: File; onChooseAnother: () => void; onClose: () => void }) {
    const { team, member, file } = props;
    const id = member.member_id;
    const [text, setText] = React.useState("");
    const [checks, setChecks] = React.useState<Record<Mode, Check> | null>(null);
    const [mode, setMode] = React.useState<Mode>("add");
    const [step, setStep] = React.useState<"choose" | "preview">("choose");
    const [busy, setBusy] = React.useState(false);
    const [refused, setRefused] = React.useState<string | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    const check = (content: string, m: Mode): Promise<Check> => team.ui_kb_import_check(id, content, m);

    React.useEffect(() => {
        let live = true;
        (async () => {
            const content = await readKbFile(file);
            const add = await check(content, "add");
            const replace = await check(content, "replace");
            if (!live) return;
            setText(content);
            setChecks({ add, replace });
            if (!add.knowledge.now && !add.reminders.now) setStep("preview");
        })().catch(e => { if (live) setRefused(errorText(e)); });
        return () => { live = false; };
    }, []);

    // Ask again for the chosen mode: the numbers and the state must be the current ones.
    const recheck = async () => {
        const fresh = await check(text, mode);
        setChecks(c => ({ ...c!, [mode]: fresh }));
    };
    const run = async (fn: () => Promise<void>) => {
        setBusy(true); setError(null);
        try { await fn(); } catch (e) { setError(errorText(e)); }
        setBusy(false);
    };
    const proceed = () => run(async () => { await recheck(); setStep("preview"); });
    const save = () => run(async () => {
        try {
            await team.ui_kb_import(id, text, mode, mode === "replace" ? checks!.replace.state : "");
        } catch (e) {
            await recheck();
            throw e;
        }
        props.onClose();
    });

    const has = !!checks && !!(checks.add.knowledge.now || checks.add.reminders.now);
    const cancel = <Clickable onClick={props.onClose}><button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button></Clickable>;
    const primary = (label: string, onClick: () => void, testId: string) => (
        <Clickable onClick={onClick}>
            <button data-dialog-button="main" className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={busy} data-testid={testId}>{label}</button>
        </Clickable>
    );
    const choosing = has && step === "choose";
    const title = (choosing ? t("kb_has_title") : t("kb_import_title")).replace("{name}", member.name);

    let body: React.ReactNode, action: React.ReactNode = null;
    if (refused !== null) {
        body = (
            <>
                <div className="teams_settings__error" data-testid="kb-import-refused">{refused}</div>
                <div className="teams_settings__hint">{t("kb_nothing_changed")}</div>
            </>
        );
        action = primary(t("kb_choose_another"), props.onChooseAnother, "kb-import-another");
    } else if (!checks) {
        body = <div className="teams_settings__hint">{t("kb_loading")}</div>;
    } else if (choosing) {
        const { add, replace } = checks;
        const k = replace.knowledge, r = replace.reminders;
        const inFile = both(add.knowledge.new + add.knowledge.same + add.knowledge.different, add.reminders.new + add.reminders.same + add.reminders.different);
        const choice = (m: Mode, name: string, hint: string) => (
            <label className="kb_dialog__choice">
                <input type="radio" name="kb-import-mode" checked={mode === m} onChange={() => setMode(m)} data-testid={`kb-import-${m}`} />
                <span>
                    <span className="kb_dialog__choice_name">{name}</span>
                    <span className="kb_dialog__choice_hint">{hint}</span>
                </span>
            </label>
        );
        body = (
            <>
                <div className="teams_settings__hint">{t("kb_now_and_file").replace("{now}", both(add.knowledge.now, add.reminders.now)).replace("{file}", inFile)}</div>
                {choice("add", t("kb_mode_add"), t("kb_mode_add_hint").replace("{what}", both(add.knowledge.new, add.reminders.new)))}
                {choice("replace", t("kb_mode_replace"), t("kb_mode_replace_hint")
                    .replace("{new}", both(k.new, r.new))
                    .replace("{changed}", both(k.different, r.different))
                    .replace("{removed}", both(k.removed, r.removed)))}
                {error && <div className="teams_settings__error">{error}</div>}
            </>
        );
        action = primary(t("kb_continue"), proceed, "kb-import-continue");
    } else {
        body = <Preview check={checks[mode]} mode={mode} file={file.name} member={member.name} error={error}
                        onChange={has ? () => { setError(null); setStep("choose"); } : undefined} />;
        action = primary(t("kb_import"), save, "kb-import-save");
    }
    return (
        <Dialog onTop title={title} onClose={props.onClose}>
            <div className="kb_dialog" data-testid="kb-import-dialog">
                <div className="kb_dialog__scroll">{body}</div>
                <div className="activity_bar__dialog_actions">{cancel}{action}</div>
            </div>
        </Dialog>
    );
}

function Preview(props: { check: Check; mode: Mode; file: string; member: string; error: string | null; onChange?: () => void }) {
    const { check, mode } = props;
    const summary = (label: string, p: Part) => {
        const part = (key: string, n: number) => t(key as any).replace("{n}", String(n));
        const parts = [part("kb_n_new", p.new)];
        if (p.same) parts.push(part("kb_n_same", p.same));
        if (p.different) parts.push(part(mode === "replace" ? "kb_n_changed" : p.different === 1 ? "kb_n_differs" : "kb_n_differ", p.different));
        if (p.removed) parts.push(part("kb_n_removed", p.removed));
        return <div>{label}: {parts.join(", ")}</div>;
    };
    const comesIn = cards(check.new_entries, check.new_events, check.new_timed);
    const removed = cards(check.removed_entries, check.removed_events, check.removed_timed);
    const notTaken = [...check.knowledge.not_taken, ...check.reminders.not_taken];
    const [before, after] = t(check.name ? "kb_file_named" : "kb_file_line").split("{file}");
    return (
        <>
            <div className="teams_settings__hint">{before}<b>{props.file}</b>{after.replace("{name}", check.name)}</div>
            {props.onChange && (
                <div className="teams_settings__hint">
                    {mode === "add" ? t("kb_adding") : t("kb_replacing")}{" "}
                    <button className="teams_settings__link kb_dialog__change" onClick={props.onChange} data-testid="kb-import-change">{t("kb_change")}</button>
                </div>
            )}
            <div className="kb_dialog__lines">
                {summary(t("kb_entries"), check.knowledge)}
                {summary(t("kb_reminders"), check.reminders)}
            </div>
            {comesIn.length > 0 && (
                <>
                    <div className="activity_bar__settings_section_title">{t("kb_comes_in")}</div>
                    <div className="kb_dialog__cards" data-testid="kb-import-new">{comesIn}</div>
                </>
            )}
            {removed.length > 0 && (
                <>
                    <div className="activity_bar__settings_section_title">{t("kb_is_removed")}</div>
                    <div className="kb_dialog__cards" data-testid="kb-import-removed">{removed}</div>
                </>
            )}
            {notTaken.length > 0 && (
                <>
                    <div className="activity_bar__settings_section_title">{t("kb_not_taken")}</div>
                    <div className="kb_dialog__lines">{notTaken.map((l, i) => <div key={i}>{l}</div>)}</div>
                </>
            )}
            {comesIn.length > 0 && <div className="teams_settings__hint">{t("kb_become_instructions").replace("{name}", props.member)}</div>}
            {props.error && <div className="teams_settings__error">{props.error}</div>}
        </>
    );
}

function cards(entries: FileEntry[], events: Record<string, string>, timed: FileTimer[]): React.ReactNode[] {
    const card = (key: string, text: React.ReactNode, meta: string, why?: string) => (
        <div key={key} className="member_knowledge__entry">
            <div className="member_knowledge__text">{text}</div>
            {why && <div className="member_knowledge__why">{t("team_kb_why")}: {why}</div>}
            <div className="member_knowledge__meta">{meta}</div>
        </div>
    );
    const reminder = (what: string) => `${t("kb_reminder")} · ${what}`;
    return [
        ...entries.map((e, i) => card(`k${i}`, (
            <>
                {e.pinned && <span className="member_knowledge__pinned"><Icon name="pin" /> {t("team_kb_pinned")}</span>}
                {e.text}
            </>
        ), t(`kb_one_${e.kind}` as any), e.why)),
        ...Object.entries(events).map(([event, text]) => card(`e${event}`, text, reminder(event))),
        ...timed.map((x, i) => {
            // days + time (a clock, UTC) or an interval
            const when = x.every.includes(":") ? `${x.every} (UTC)` : t("kb_every").replace("{every}", x.every);
            return card(`t${i}`, x.text, reminder(x.enabled ? when : `${when} · ${t("kb_off")}`));
        }),
    ];
}
