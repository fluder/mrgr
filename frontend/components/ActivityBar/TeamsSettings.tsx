import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { unsavedGuard, useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import { appStore } from "@/app_store";
import type { TeamStore } from "@/app_store/agent/Team.generated";
import type { TeamMemberStore } from "@/app_store/agent/TeamMember.generated";
import { t } from "@/i18n";
import { InlineConfirm, RowMenu } from "@/components/TeamSettings/c.RowMenu";
import "./s.teams.css";
import { TextInput } from "@/components/toolkit/TextInput";
import { Icon } from "@/components/toolkit/Icon";

// Settings → Teams: pages with breadcrumbs (no accordions): teams › team › member › templates › template.
type Level = "all" | "team" | "member";
type Page =
    | { kind: "teams" }
    | { kind: "team"; teamId: string }
    | { kind: "member"; teamId: string; memberId: string }
    | { kind: "templates"; level: Level; teamId?: string; memberId?: string }
    | { kind: "template"; level: Level; name: string; teamId?: string; memberId?: string };

interface TemplateInfo { name: string; overridden: boolean; source: string }
interface TemplateDetail {
    name: string; level: string; text: string; overridden: boolean;
    replaces_source: string; replaces_text: string; header: string;
}

const catalog = () => appStore.agent.session?.teams ?? null;
const findTeam = (id?: string): TeamStore | null => catalog()?.teams.find(tm => tm.id === id) ?? null;
const findMember = (teamId?: string, memberId?: string): TeamMemberStore | null =>
    findTeam(teamId)?.members.find(m => m.id === memberId) ?? null;

function errorText(e: any): string {
    return e?.message ?? String(e);
}

export const TeamsSettings = observer(function TeamsSettings() {
    // "Edit personas in Team templates" (Team settings dialog) opens on that team's page.
    const [stack, setStack] = React.useState<Page[]>(() => {
        const teamId = appStore.state.takeTeamsPage();
        return teamId ? [{ kind: "teams" }, { kind: "team", teamId }] : [{ kind: "teams" }];
    });
    const page = stack[stack.length - 1];
    // Moving to another page drops the current page's form: ask first if it has unsaved edits.
    const push = (p: Page) => unsavedGuard.guardLeave(() => setStack(s => [...s, p]));
    const goTo = (index: number) => unsavedGuard.guardLeave(() => setStack(s => s.slice(0, index + 1)));
    const pop = () => setStack(s => (s.length > 1 ? s.slice(0, -1) : s));

    if (!catalog()) return <div className="teams_settings__empty">{t("teams_not_connected")}</div>;

    return (
        <div className="teams_settings">
            {stack.length > 1 && <Breadcrumbs stack={stack} goTo={goTo} />}
            {page.kind === "teams" && <TeamsPage push={push} />}
            {page.kind === "team" && <TeamPage teamId={page.teamId} push={push} />}
            {page.kind === "member" && <MemberPage teamId={page.teamId} memberId={page.memberId} push={push} />}
            {page.kind === "templates" && <TemplatesPage level={page.level} teamId={page.teamId} memberId={page.memberId} push={push} />}
            {page.kind === "template" && <TemplatePage {...page} pop={pop} />}
        </div>
    );
});

function crumbLabel(p: Page): string {
    switch (p.kind) {
        case "teams": return t("teams_title");
        case "team": return findTeam(p.teamId)?.name ?? "?";
        case "member": return findMember(p.teamId, p.memberId)?.name ?? "?";
        case "templates": return p.level === "all" ? t("teams_templates_all") : t("teams_templates");
        case "template": return p.name;
    }
}

const Breadcrumbs = observer(function Breadcrumbs(props: { stack: Page[]; goTo: (i: number) => void }) {
    return (
        <div className="teams_settings__crumbs">
            {props.stack.map((p, i) => (
                <React.Fragment key={i}>
                    {i > 0 && <span className="teams_settings__crumb_sep"><Icon name="chevron-right" line /></span>}
                    {i < props.stack.length - 1 ? (
                        <Clickable onClick={() => props.goTo(i)}>
                            <button className="teams_settings__crumb teams_settings__crumb--link">{crumbLabel(p)}</button>
                        </Clickable>
                    ) : (
                        <span className="teams_settings__crumb">{crumbLabel(p)}</span>
                    )}
                </React.Fragment>
            ))}
        </div>
    );
});

function Row(props: { title: string; detail?: string; onClick: () => void; testId?: string }) {
    return (
        <Clickable onClick={props.onClick}>
            <button className="teams_settings__row" data-testid={props.testId}>
                <span className="teams_settings__row_title">{props.title}</span>
                {props.detail && <span className="teams_settings__row_detail">{props.detail}</span>}
                <span className="teams_settings__row_chevron"><Icon name="chevron-right" line /></span>
            </button>
        </Clickable>
    );
}

function useOverridden(level: Level, teamId?: string, memberId?: string): number | null {
    const [count, setCount] = React.useState<number | null>(null);
    React.useEffect(() => {
        let alive = true;
        catalog()?.overridden_count(level, teamId ?? null, memberId ?? null)
            .then((n: number) => { if (alive) setCount(n); })
            .catch(() => { if (alive) setCount(null); });
        return () => { alive = false; };
    }, [level, teamId, memberId]);
    return count;
}

const overriddenLabel = (n: number | null) => (n === null ? "" : t("teams_overridden_count").replace("{n}", String(n)));

// "1 member", "3 members": the plural form of the UI's language.
function membersLabel(n: number): string {
    const lang = appStore.settings.currentSettings?.language ?? "en";
    const cat = new Intl.PluralRules(lang === "ua" ? "uk" : lang).select(n);
    const key = cat === "one" ? "teams_members_count_one" : cat === "few" ? "teams_members_count_few" : "teams_members_count_many";
    return t(key).replace("{n}", String(n));
}

// The proposed name of a new team, numbered when taken (case-insensitive): "New team 2".
function freeTeamName(taken: string[]): string {
    const names = new Set(taken.map(n => n.toLowerCase()));
    const base = t("teams_new_team_name");
    let name = base;
    for (let n = 2; names.has(name.toLowerCase()); n++) name = `${base} ${n}`;
    return name;
}

// The team list: click opens the Team settings dialog; "⋯" has Duplicate / Remove (asked in the row).
const TeamsPage = observer(function TeamsPage(props: { push: (p: Page) => void }) {
    const teams = catalog()!.teams;
    const allCount = useOverridden("all");
    const [error, setError] = React.useState<string | null>(null);
    const [asked, setAsked] = React.useState<string | null>(null);
    const run = async (fn: () => Promise<any>) => {
        setError(null);
        try { await fn(); } catch (e) { setError(errorText(e)); }
    };
    // A removal the agent refused: its reason covers the team's row until closed.
    const [refused, setRefused] = React.useState<{ id: string; reason: string } | null>(null);
    const [removing, setRemoving] = React.useState(false);
    const remove = async (id: string) => {
        setAsked(null);
        setRemoving(true);
        try { await catalog()!.remove_team(id); } catch (e) { setRefused({ id, reason: errorText(e) }); }
        setRemoving(false);
    };
    // Save must not close over an open question, nor before the answer to a removal is shown.
    useUnsavedChanges(removing || teams.some(x => x.id === asked));
    const addTeam = () => run(async () => {
        const team = await catalog()!.create_team(freeTeamName(teams.map(x => x.name)));
        if (team?.id) appStore.state.requestTeamSettings(team.id);
    });
    return (
        <div className="teams_settings__page">
            <Row title={t("teams_templates_all")} detail={overriddenLabel(allCount)}
                 onClick={() => props.push({ kind: "templates", level: "all" })} />
            <div className="teams_settings__list">
                {teams.length === 0 && <div className="teams_settings__empty">{t("teams_empty")}</div>}
                {teams.map(team => {
                    const asking = asked === team.id;
                    const reason = refused?.id === team.id ? refused.reason : null;
                    return (
                        // The row keeps its place under the question / reason, so nothing below moves.
                        <div key={team.id} className="teams_settings__team_slot">
                            <div className={"team_settings__team_line" + (asking || reason ? " teams_settings__covered" : "")}>
                                <Row title={team.name} testId={`team-row-${team.name}`}
                                     detail={membersLabel(team.members.length)
                                         + (team.used_in.length ? " · " + t("teams_used_in").replace("{list}", team.used_in.join(", ")) : "")}
                                     onClick={() => appStore.state.requestTeamSettings(team.id)} />
                                <RowMenu testId={`team-menu-${team.name}`} onDuplicate={() => run(() => catalog()!.copy_team(team.id))}
                                         onRemove={() => { setRefused(null); setAsked(team.id); }} />
                            </div>
                            {asking && (
                                <div className="teams_settings__over">
                                    <InlineConfirm name={team.name} onConfirm={() => remove(team.id)} onCancel={() => setAsked(null)} />
                                </div>
                            )}
                            {reason && !asking && (
                                <div className="teams_settings__over">
                                    <div className="team_settings__ask" data-testid="remove-refused" role="alert">
                                        <span className="team_settings__ask_text">{reason}</span>
                                        <Clickable onClick={() => setRefused(null)}><button className="team_settings__ask_btn">{t("md_link_ok")}</button></Clickable>
                                    </div>
                                </div>
                            )}
                        </div>
                    );
                })}
            </div>
            {error && <div className="teams_settings__error">{error}</div>}
            <div className="teams_settings__actions">
                <Clickable onClick={addTeam}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" data-testid="add-team">+ {t("teams_add_team")}</button>
                </Clickable>
            </div>
        </div>
    );
});

// Personas of a team until the Team templates layer exists: its members (persona page each) and the team's templates.
const TeamPage = observer(function TeamPage(props: { teamId: string; push: (p: Page) => void }) {
    const team = findTeam(props.teamId);
    const count = useOverridden("team", props.teamId);
    if (!team) return <div className="teams_settings__empty">{t("teams_not_found")}</div>;
    return (
        <div className="teams_settings__page">
            <div className="activity_bar__settings_section_title">{t("teams_members")}</div>
            <div className="teams_settings__list">
                {team.members.length === 0 && <div className="teams_settings__empty">{t("teams_no_members")}</div>}
                {team.members.map(m => (
                    <Row key={m.id} title={m.name} detail={m.role} testId={`member-row-${m.name}`}
                         onClick={() => props.push({ kind: "member", teamId: team.id, memberId: m.id })} />
                ))}
            </div>
            <Row title={t("teams_templates")} detail={overriddenLabel(count)}
                 onClick={() => props.push({ kind: "templates", level: "team", teamId: team.id })} />
            <Clickable onClick={() => appStore.state.requestTeamSettings(team.id)}>
                <button className="team_settings__link" data-testid="to-team-settings">{t("ts_open_team_settings")}</button>
            </Clickable>
        </div>
    );
});

// Persona of one member (name, role, models are in Team settings).
const MemberPage = observer(function MemberPage(props: { teamId: string; memberId: string; push: (p: Page) => void }) {
    const member = findMember(props.teamId, props.memberId);
    const [persona, setPersona] = React.useState(member?.persona ?? "");
    const [error, setError] = React.useState<string | null>(null);
    const [saved, setSaved] = React.useState(false);
    const count = useOverridden("member", props.teamId, props.memberId);
    useUnsavedChanges(!!member && persona !== member.persona);
    if (!member) return <div className="teams_settings__empty">{t("teams_not_found")}</div>;
    const save = async () => {
        setError(null);
        try {
            await catalog()!.update_member(props.teamId, props.memberId, member.name, member.role, persona,
                member.backend || null, member.model || null, member.effort || null);
            setSaved(true);
        } catch (e) { setError(errorText(e)); }
    };
    return (
        <div className="teams_settings__page">
            <label className="teams_settings__field">
                <span className="teams_settings__label">{t("teams_persona")}</span>
                <TextInput isTextArea rows={8} className="teams_settings__textarea" testId="member-persona" value={persona}
                          placeholder={t("teams_persona_placeholder")} onChange={v => { setSaved(false); setPersona(v); }} />
            </label>
            <Row title={t("teams_templates")} detail={overriddenLabel(count)}
                 onClick={() => props.push({ kind: "templates", level: "member", teamId: props.teamId, memberId: props.memberId })} />
            {error && <div className="teams_settings__error">{error}</div>}
            <div className="teams_settings__actions">
                <span className="teams_settings__spacer" />
                {saved && <span className="teams_settings__ok">{t("teams_saved")}</span>}
                <Clickable onClick={save}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" data-testid="member-save">{t("teams_save")}</button>
                </Clickable>
            </div>
        </div>
    );
});

function TemplatesPage(props: { level: Level; teamId?: string; memberId?: string; push: (p: Page) => void }) {
    const [items, setItems] = React.useState<TemplateInfo[] | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    React.useEffect(() => {
        let alive = true;
        catalog()!.list_templates(props.level, props.teamId ?? null, props.memberId ?? null)
            .then((list: TemplateInfo[]) => { if (alive) setItems(list); })
            .catch((e: any) => { if (alive) setError(errorText(e)); });
        return () => { alive = false; };
    }, [props.level, props.teamId, props.memberId]);
    const sourceLabel = (s: string) => (s === "here" ? t("teams_template_here")
        : s === "built-in" ? t("teams_template_builtin") : t("teams_template_from").replace("{source}", s));
    return (
        <div className="teams_settings__page">
            <div className="teams_settings__hint">{t("teams_templates_hint")}</div>
            {error && <div className="teams_settings__error">{error}</div>}
            {!items && !error && <div className="teams_settings__empty">…</div>}
            <div className="teams_settings__list">
                {(items ?? []).map(i => (
                    <Row key={i.name} title={i.name} detail={sourceLabel(i.source)} testId={`template-row-${i.name}`}
                         onClick={() => props.push({ kind: "template", level: props.level, name: i.name, teamId: props.teamId, memberId: props.memberId })} />
                ))}
            </div>
        </div>
    );
}

function TemplatePage(props: { level: Level; name: string; teamId?: string; memberId?: string; pop: () => void }) {
    const [detail, setDetail] = React.useState<TemplateDetail | null>(null);
    const [text, setText] = React.useState("");
    const [showDiff, setShowDiff] = React.useState(false);
    const [error, setError] = React.useState<string | null>(null);
    const [saved, setSaved] = React.useState(false);
    const load = React.useCallback(() => {
        catalog()!.get_template(props.level, props.name, props.teamId ?? null, props.memberId ?? null)
            .then((d: TemplateDetail) => { setDetail(d); setText(d.text); })
            .catch((e: any) => setError(errorText(e)));
    }, [props.level, props.name, props.teamId, props.memberId]);
    React.useEffect(load, [load]);
    useUnsavedChanges(!!detail && text !== detail.text);
    if (!detail) return <div className="teams_settings__page">{error ? <div className="teams_settings__error">{error}</div> : "…"}</div>;
    const save = async () => {
        setError(null); setSaved(false);
        try {
            await catalog()!.save_template(props.level, props.name, text, props.teamId ?? null, props.memberId ?? null);
            setSaved(true);
            load();
        } catch (e) { setError(errorText(e)); }
    };
    const reset = async () => {
        setError(null); setSaved(false);
        try {
            await catalog()!.reset_template(props.level, props.name, props.teamId ?? null, props.memberId ?? null);
            load();
        } catch (e) { setError(errorText(e)); }
    };
    return (
        <div className="teams_settings__page">
            <div className="teams_settings__hint">
                {detail.overridden ? t("teams_template_overridden_here") : t("teams_template_inherited").replace("{source}", detail.replaces_source)}
                {" · "}{t("teams_template_replaces").replace("{source}", detail.replaces_source)}
            </div>
            {detail.header && <pre className="teams_settings__template_header">{detail.header}</pre>}
            <TextInput isTextArea rows={16} className="teams_settings__textarea teams_settings__textarea--code" testId="template-text"
                      value={text} onChange={v => { setSaved(false); setText(v); }} />
            <Clickable onClick={() => setShowDiff(v => !v)}>
                <button className="teams_settings__link">{showDiff ? t("teams_hide_diff") : t("teams_show_diff")}</button>
            </Clickable>
            {showDiff && <SimpleDiff before={detail.replaces_text} after={text} />}
            <div className="teams_settings__hint">{t("teams_template_applies")}</div>
            {error && <div className="teams_settings__error">{error}</div>}
            <div className="teams_settings__actions">
                <Clickable onClick={reset}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" disabled={!detail.overridden}>
                        {t("teams_template_reset").replace("{source}", detail.replaces_source)}
                    </button>
                </Clickable>
                <span className="teams_settings__spacer" />
                {saved && <span className="teams_settings__ok">{t("teams_saved")}</span>}
                <Clickable onClick={save}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" data-testid="template-save">{t("teams_save")}</button>
                </Clickable>
            </div>
        </div>
    );
}

// Line diff (LCS) of what an override replaces vs. its new text.
function SimpleDiff(props: { before: string; after: string }) {
    const a = props.before.split("\n");
    const b = props.after.split("\n");
    const n = a.length, m = b.length;
    const dp: number[][] = Array.from({ length: n + 1 }, () => new Array(m + 1).fill(0));
    for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--)
        dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
    const lines: { kind: " " | "-" | "+"; text: string }[] = [];
    let i = 0, j = 0;
    while (i < n && j < m) {
        if (a[i] === b[j]) { lines.push({ kind: " ", text: a[i] }); i++; j++; }
        else if (dp[i + 1][j] >= dp[i][j + 1]) lines.push({ kind: "-", text: a[i++] });
        else lines.push({ kind: "+", text: b[j++] });
    }
    while (i < n) lines.push({ kind: "-", text: a[i++] });
    while (j < m) lines.push({ kind: "+", text: b[j++] });
    return (
        <pre className="teams_settings__diff">
            {lines.map((l, k) => (
                <div key={k} className={`teams_settings__diff_line teams_settings__diff_line--${l.kind === "+" ? "add" : l.kind === "-" ? "del" : "same"}`}>
                    {l.kind} {l.text}
                </div>
            ))}
        </pre>
    );
}
