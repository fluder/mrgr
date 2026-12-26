import React from "react";
import { observer } from "mobx-react-lite";
import { unsavedGuard, useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import { Clickable } from "@/components/toolkit/Clickable";
import { DialogFrame } from "@/components/TeamSettings/c.DialogFrame";
import { SettingRow } from "@/components/TeamSettings/c.SettingRow";
import { declOf, useDeclaration } from "@/components/TeamSettings/declaration";
import { appStore } from "@/app_store";
import { ManagedRepositorySessionStore } from "@/app_store/agent";
import { AgentPaneStore } from "../store";
import { ProjectLinks } from "./ProjectLinks";
import { ProjectLinksStore } from "./links";
import { t } from "@/i18n";
import "./s.team.css";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";

type Tab = "general" | "budget" | "telegram";
const decl = (key: string, name: string, unit = "tokens", desc = "") => ({ name, desc, unit, key });

// Which team works on this project and its per-project values: team + branch, members here, rounds limit, budgets, Telegram.
// The team's own values (members, models, sessions) are in Team settings.
export const ProjectTeamDialog = observer(function ProjectTeamDialog(props: { store: AgentPaneStore }) {
    const { store } = props;
    const team = store.team;
    const teams = appStore.agent.session?.teams?.teams ?? [];
    const container = appStore.agent.session.container;
    const branches = container instanceof ManagedRepositorySessionStore ? container.branches : [];
    const currentBranch = container instanceof ManagedRepositorySessionStore ? (container.workspace?.name ?? "") : "";
    const settings = team?.settings;

    const [tab, setTab] = React.useState<Tab>("general");
    const [teamId, setTeamId] = React.useState<string>(team?.team_id ?? teams[0]?.id ?? "");
    const selected = teams.find(tm => tm.id === teamId) ?? null;
    const initialOn = () => {
        const tm = teams.find(x => x.id === teamId);
        if (!tm) return [] as string[];
        if (team?.team_id === teamId) return team.members.filter(m => m.on).map(m => m.member_id);
        return tm.members.map(m => m.id);
    };
    const [on, setOn] = React.useState<string[]>(initialOn);
    const [branch, setBranch] = React.useState<string>(team?.branch ?? currentBranch);
    const [rounds, setRounds] = React.useState(settings?.rounds_limit ?? 6);
    // Telegram bots of the members here (per project): token (masked) and allowed Telegram ids.
    const initialTg = () => Object.fromEntries((team?.members ?? []).map(m =>
        [m.member_id, { token: m.telegram_token ?? "", ids: (m.telegram_ids ?? []).join(", ") }]));
    const [tg, setTg] = React.useState<Record<string, { token: string; ids: string }>>(initialTg);
    const setTgField = (id: string, patch: Partial<{ token: string; ids: string }>) =>
        setTg(all => ({ ...all, [id]: { ...(all[id] ?? { token: "", ids: "" }), ...patch } }));
    // Daily token budget (0 = no limit): team cached + non-cached, per requester (you, Telegram people; on the total), default for others.
    const budget = settings?.budget;
    const [limitCached, setLimitCached] = React.useState(budget?.daily_limit_cached ?? 0);
    const [limitNonCached, setLimitNonCached] = React.useState(budget?.daily_limit_non_cached ?? 0);
    const [defaultLimit, setDefaultLimit] = React.useState(budget?.default_requester_limit ?? 0);
    const [requesterLimits, setRequesterLimits] = React.useState<Record<string, number>>({ ...(budget?.requester_limits ?? {}) });
    const tgPeople = Array.from(new Set([
        ...Object.keys(team?.telegram_people ?? {}),
        ...Object.keys(budget?.requester_limits ?? {}).filter(k => k.startsWith("tg:")),
    ]));
    const declaration = useDeclaration();
    const idleAlertDecl = declOf(declaration, "idle_alert_seconds");
    const warnDecl = declOf(declaration, "budget_warn_percent");
    const [idleAlert, setIdleAlert] = React.useState(settings?.idle_alert_seconds ?? 600);
    const [warn, setWarn] = React.useState(budget?.warn_percent ?? 80);
    const [notify, setNotify] = React.useState<string[]>(budget?.notify ?? []);
    const [error, setError] = React.useState<string | null>(null);
    const [busy, setBusy] = React.useState(false);
    const links = React.useMemo(() => (team ? new ProjectLinksStore(team) : null), [team]);

    React.useEffect(() => { setOn(initialOn()); }, [teamId]);

    // Unsaved = any field differs from what the dialog opened with.
    const formKey = JSON.stringify([teamId, [...on].sort(), branch, rounds, idleAlert, warn, tg, limitCached, limitNonCached, defaultLimit, requesterLimits, notify]);
    const [openedWith] = React.useState(formKey);
    useUnsavedChanges(formKey !== openedWith || !!links?.dirty);

    const close = () => store.setTeamDialogOpen(false);
    const closeAsking = () => unsavedGuard.guardLeave(close);
    const openTeamSettings = () => unsavedGuard.guardLeave(() => { close(); appStore.state.requestTeamSettings(teamId); });
    const save = async () => {
        if (!team) return;
        setBusy(true); setError(null);
        try {
            const linkLimit = declOf(declaration, "link_messages_limit");
            const saveLinks = () => links?.save(Number(linkLimit?.default ?? 6));
            links?.checkLimits(linkLimit?.min ?? 1);
            // Link edits are saved also when another team was chosen: before the switch, their contact is of this one.
            if (!sameTeam) await saveLinks();
            // The budget belongs to the team shown here; for a newly chosen team, keep the stored one.
            const newBudget = team.team_id === teamId ? {
                daily_limit_cached: limitCached,
                daily_limit_non_cached: limitNonCached,
                requester_limits: Object.fromEntries(Object.entries(requesterLimits).filter(([, v]) => v > 0)),
                default_requester_limit: defaultLimit,
                notify,
                warn_percent: warn,
            } : undefined;
            // Session values live with the team now (TeamCatalog.set_setting): not passed here.
            await team.configure(teamId || null, on, branch || null, undefined, undefined, undefined,
                rounds, null, newBudget, undefined, undefined, undefined, undefined, idleAlert);
            if (team.team_id === teamId) {
                for (const m of team.members) {
                    const v = tg[m.member_id];
                    if (v && (v.token !== (m.telegram_token ?? "") || v.ids !== (m.telegram_ids ?? []).join(", "))) {
                        await team.set_telegram(m.member_id, v.token, v.ids);
                    }
                }
            }
            // After the members: the contact must be one that is on.
            if (sameTeam) await saveLinks();
            close();
        } catch (e: any) {
            setError(e?.message ?? String(e));
        } finally {
            setBusy(false);
        }
    };
    const sameTeam = !!selected && team?.team_id === teamId;
    const toggle = (id: string) => setOn(list => (list.includes(id) ? list.filter(x => x !== id) : [...list, id]));
    // A field without a number goes back to the saved value.
    const orSaved = (set: (v: number) => void, saved: number) => (v: number | null) => set(v ?? saved);
    const limitRow = (d: ReturnType<typeof decl>, value: number, saved: number, onChange: (v: number) => void) =>
        <SettingRow key={d.key} decl={d} value={value} onChange={orSaved(onChange, saved)} testId={d.key} />;
    const requesterRow = (d: ReturnType<typeof decl>, party: string) =>
        limitRow(d, requesterLimits[party] ?? 0, budget?.requester_limits?.[party] ?? 0, v => setRequesterLimits(all => ({ ...all, [party]: v })));
    const notice = store.budgetNotice(notify);

    const tabs: [Tab, string][] = [["general", t("ts_tab_general")], ["budget", t("ts_tab_budget")], ["telegram", t("ts_tab_telegram")]];
    const actions = (
        <>
            <span className="teams_settings__error team_settings__spacer">{error}</span>
            <Clickable onClick={closeAsking}>
                <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button>
            </Clickable>
            {teams.length > 0 && (
                <Clickable onClick={save}>
                    <button data-dialog-button="main" className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={busy || !team} data-testid="project-team-save">{t("teams_save")}</button>
                </Clickable>
            )}
        </>
    );

    return (
        <DialogFrame title={t("ts_project_title")} tabs={tabs} tab={tab} onTab={id => setTab(id as Tab)} onClose={closeAsking} actions={actions} testId="project-team-dialog">
            {teams.length === 0 ? (
                <div className="project_team_dialog__empty">
                    <div>{t("team_dialog_no_teams")}</div>
                    <Clickable onClick={() => unsavedGuard.guardLeave(() => { close(); appStore.state.requestSettings("teams"); })}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create">{t("team_dialog_open_settings")}</button>
                    </Clickable>
                </div>
            ) : (
                <>
                    {tab === "general" && (
                        <>
                            <div className="team_settings__pair">
                                <label className="teams_settings__field">
                                    <span className="teams_settings__label">{t("team_dialog_team")}</span>
                                    <SelectInput className="teams_settings__select_input" testId="project-team-select" value={teamId} onChange={v => setTeamId(v ?? "")}
                                        options={[{ value: "", title: t("team_dialog_none") }, ...teams.map(tm => ({ value: tm.id, title: tm.name }))]} />
                                </label>
                                <label className="teams_settings__field">
                                    <span className="teams_settings__label">{t("team_dialog_branch")}</span>
                                    <SelectInput className="teams_settings__select_input" testId="project-team-branch" value={branch} onChange={v => setBranch(v ?? "")}
                                        options={[...branches, ...(branch && !branches.includes(branch) ? [branch] : [])].map(b => ({ value: b, title: b }))} />
                                </label>
                            </div>
                            {selected && (
                                <div className="activity_bar__settings_section">
                                    <div className="activity_bar__settings_section_title">{t("team_dialog_members")}</div>
                                    <div className="project_team_dialog__members">
                                        {selected.members.length === 0 && <span className="teams_settings__hint">{t("teams_no_members")}</span>}
                                        {selected.members.map(m => (
                                            <label key={m.id} className="project_team_dialog__check">
                                                <input type="checkbox" checked={on.includes(m.id)} onChange={() => toggle(m.id)} data-testid={`project-team-member-${m.name}`} />
                                                <span>{m.name}</span>
                                            </label>
                                        ))}
                                    </div>
                                </div>
                            )}
                            <div className="activity_bar__settings_section">
                                <div className="activity_bar__settings_section_title">{t("ts_conversation")}</div>
                                {limitRow(decl("rounds_limit", t("team_dialog_rounds"), ""), rounds, settings?.rounds_limit ?? 6, v => setRounds(Math.max(1, v)))}
                                {idleAlertDecl && <SettingRow decl={idleAlertDecl} testId="idle_alert_seconds" value={idleAlert} onChange={orSaved(setIdleAlert, settings?.idle_alert_seconds ?? 600)} marked={idleAlert !== idleAlertDecl.default} onReset={idleAlert !== idleAlertDecl.default ? () => setIdleAlert(idleAlertDecl.default as number) : undefined} />}
                            </div>
                            {sameTeam && <ProjectLinks team={team!} links={links!} />}
                            {selected && (
                                <div className="teams_settings__hint">
                                    {t("ts_team_settings_hint")} <button className="team_settings__link" data-testid="team-settings-link" onClick={openTeamSettings}>{t("ts_team_settings_link")}</button>
                                </div>
                            )}
                        </>
                    )}
                    {tab === "budget" && (sameTeam ? (
                        <div className="activity_bar__settings_section" data-testid="project-team-budget">
                            <div className="teams_settings__hint">{t("team_dialog_budget_hint")}</div>
                            {limitRow(decl("budget-team-cached", t("team_dialog_budget_team_cached")), limitCached, budget?.daily_limit_cached ?? 0, setLimitCached)}
                            {limitRow(decl("budget-team-non-cached", t("team_dialog_budget_team_non_cached")), limitNonCached, budget?.daily_limit_non_cached ?? 0, setLimitNonCached)}
                            {requesterRow(decl("budget-user", t("team_dialog_budget_user")), "user")}
                            {tgPeople.map(party => requesterRow(decl(`budget-${party}`, `${team?.telegram_people?.[party] || party} · Telegram`), party))}
                            {limitRow(decl("budget-default", t("team_dialog_budget_default")), defaultLimit, budget?.default_requester_limit ?? 0, setDefaultLimit)}
                            {warnDecl && <SettingRow decl={warnDecl} testId="budget_warn_percent" value={warn} onChange={orSaved(setWarn, budget?.warn_percent ?? 80)} marked={warn !== warnDecl.default} onReset={warn !== warnDecl.default ? () => setWarn(warnDecl.default as number) : undefined} />}
                            <div className="team_settings__row">
                                <div className="team_settings__row_name">{t("team_dialog_budget_notice")}</div>
                                <SelectInput className="project_team_dialog__notice" testId="project-team-budget-notify" searchable
                                    value={notice.value} options={notice.options} onChange={v => setNotify(v ? v.split(",") : [])} />
                            </div>
                        </div>
                    ) : <div className="teams_settings__hint">{t("ts_save_team_first")}</div>)}
                    {tab === "telegram" && (sameTeam ? (
                        <div className="activity_bar__settings_section">
                            <div className="teams_settings__hint">{t("team_dialog_telegram_hint")}</div>
                            {team!.members.map(m => (
                                <div key={m.member_id} className="teams_settings__field_row">
                                    <label className="teams_settings__field">
                                        <span className="teams_settings__label">{m.name} · {t("team_dialog_telegram_token")}</span>
                                        <TextInput className="teams_settings__input" password selectOnFocus
                                               testId={`project-team-telegram-token-${m.name}`}
                                               value={tg[m.member_id]?.token ?? ""}
                                               onChange={v => setTgField(m.member_id, { token: v })} />
                                    </label>
                                    <label className="teams_settings__field">
                                        <span className="teams_settings__label">{t("team_dialog_telegram_ids")}</span>
                                        <TextInput className="teams_settings__input" placeholder="123456789"
                                               testId={`project-team-telegram-ids-${m.name}`}
                                               value={tg[m.member_id]?.ids ?? ""}
                                               onChange={v => setTgField(m.member_id, { ids: v })} />
                                    </label>
                                </div>
                            ))}
                        </div>
                    ) : <div className="teams_settings__hint">{t("ts_save_team_first")}</div>)}
                </>
            )}
        </DialogFrame>
    );
});
