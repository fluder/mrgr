import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { unsavedGuard, useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import { t } from "@/i18n";
import { DialogFrame } from "./c.DialogFrame";
import { InlineConfirm, RowMenu } from "./c.RowMenu";
import { SettingRow } from "./c.SettingRow";
import { ModelsMatrix } from "./c.ModelsMatrix";
import { AddMemberDialog } from "./c.AddMemberDialog";
import { useDeclaration } from "./declaration";
import { ALL, ApplyMode, TeamSettingsStore, TeamTab } from "./store";
import "./s.team_settings.css";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";

const tabs = (): [TeamTab, string][] => [["general", t("ts_tab_general")], ["models", t("ts_tab_models")], ["sessions", t("ts_tab_sessions")]];

const Members = observer(function Members(props: { store: TeamSettingsStore }) {
    const { store } = props;
    const team = store.team!;
    const [adding, setAdding] = React.useState(false);
    return (
        <div className="activity_bar__settings_section">
            <div className="activity_bar__settings_section_title">{t("teams_members")}</div>
            {team.members.length === 0 && <div className="teams_settings__empty">{t("teams_no_members")}</div>}
            {team.members.map(m => store.asked === m.id ? (
                <InlineConfirm key={m.id} name={m.name} onConfirm={() => store.removeMember(m.id)} onCancel={() => store.ask(null)} />
            ) : (
                <div key={m.id} className="team_settings__member_line" data-testid={`member-row-${m.name}`}>
                    <TextInput className="teams_settings__input" testId="member-name" value={store.memberValue(m, "name")}
                           onChange={v => store.setMember(m, { name: v })} />
                    <TextInput className="teams_settings__input" testId="member-role" placeholder={t("teams_role")} value={store.memberValue(m, "role")}
                           onChange={v => store.setMember(m, { role: v })} />
                    <RowMenu testId={`member-menu-${m.name}`} onDuplicate={() => store.duplicateMember(m.id)} onRemove={() => store.ask(m.id)} />
                </div>
            ))}
            <div className="teams_settings__actions teams_settings__actions--left">
                <Clickable onClick={() => setAdding(true)}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" data-testid="add-member">+ {t("teams_add_member")}</button>
                </Clickable>
            </div>
            {adding && <AddMemberDialog store={store} onClose={() => setAdding(false)} />}
        </div>
    );
});

// Sessions tab: rows generated from the declaration, grouped; the scope (all members / one member) is the header select.
const Sessions = observer(function Sessions(props: { store: TeamSettingsStore }) {
    const { store } = props;
    const member = store.scope !== ALL;
    const groups = [...new Set(store.teamDecl.map(d => d.group))];
    const rows = (group: string) => store.teamDecl.filter(d => d.group === group && (!member || d.member_override));
    return (
        <>
            {groups.map(g => rows(g).length > 0 && (
                <div key={g} className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{g}</div>
                    {rows(g).map(d => {
                        const marked = store.isMarked(d);
                        const note = member && marked ? t("ts_replaces").replace("{value}", `${store.fallbackValue(d)} ${d.unit}`.trim())
                            : !member && marked ? t("ts_default_is").replace("{value}", `${store.fallbackValue(d)} ${d.unit}`.trim()) : undefined;
                        return (
                            <SettingRow key={d.key} decl={d} testId={d.key} value={store.shownValue(d)} marked={marked} muted={member && !marked}
                                        note={note} error={store.rowError(d)} onChange={v => store.setValue(d, v)}
                                        onReset={marked || store.isDraft(d) ? () => store.resetValue(d) : undefined}
                                        resetTitle={member ? t("ts_remove_override") : t("ts_reset")} />
                        );
                    })}
                </div>
            ))}
        </>
    );
});

const ScopeSelect = observer(function ScopeSelect(props: { store: TeamSettingsStore }) {
    const { store } = props;
    return (
        <SelectInput className="team_settings__scope" testId="scope-select" value={store.scope} onChange={v => store.setScope(v ?? ALL)}
            options={[{ value: ALL, title: t("ts_all_members") }, ...(store.team?.members ?? []).map(m => {
                const n = store.overrideCount(m.id);
                return { value: m.id, title: n ? t("ts_member_overrides").replace("{name}", store.memberValue(m, "name")).replace("{n}", String(n)) : store.memberValue(m, "name") };
            })]} />
    );
});

// Team settings dialog: replaces the global Settings dialog (opened from its Teams tab or from the Project team dialog).
export const TeamSettingsDialog = observer(function TeamSettingsDialog(props: {
    teamId: string; onBack: () => void; onClose: () => void; onPersonas: () => void;
}) {
    const [store] = React.useState(() => new TeamSettingsStore(props.teamId));
    const decl = useDeclaration();
    React.useEffect(() => store.setDecl(decl), [decl]);
    useUnsavedChanges(store.dirty);
    const team = store.team;
    const close = () => unsavedGuard.guardLeave(props.onClose);
    const back = () => unsavedGuard.guardLeave(props.onBack);
    const personas = () => unsavedGuard.guardLeave(props.onPersonas);
    const save = async () => { if (await store.save()) props.onClose(); };

    const crumbs = (
        <div className="team_settings__crumbs" data-testid="team-crumbs">
            <button className="team_settings__link" data-testid="crumb-settings" onClick={back}>{t("settings_title")}</button>
            <span className="team_settings__crumb_sep">›</span>
            <b>{team?.name ?? ""}</b>
        </div>
    );
    const actions = (
        <>
            <span className="teams_settings__error team_settings__spacer">{store.error}</span>
            {store.tab !== "general" && store.applyChoiceShown && (
                <>
                    {store.apply === "now" && store.needsRestart && store.restartCount > 0 && (
                        <span className="teams_settings__hint" data-testid="apply-hint">{t("ts_restarts_n").replace("{n}", String(store.restartCount))}</span>
                    )}
                    <SelectInput className="team_settings__apply" testId="apply-choice" value={store.apply} onChange={v => store.setApply((v ?? "next") as ApplyMode)}
                        options={[{ value: "next", title: t("ts_apply_next") }, { value: "now", title: t("ts_apply_now") }]} />
                </>
            )}
            {store.changedCount > 0 && <span className="teams_settings__hint" data-testid="changed-count">{t("ts_n_changed").replace("{n}", String(store.changedCount))}</span>}
            <Clickable onClick={close}><button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button></Clickable>
            <Clickable onClick={save}>
                <button data-dialog-button="main" className="activity_bar__dialog_btn activity_bar__dialog_btn--create" data-testid="team-save" disabled={!store.dirty || store.busy}>{t("teams_save")}</button>
            </Clickable>
        </>
    );
    return (
        <DialogFrame title={crumbs} tabs={tabs()} tab={store.tab} onTab={id => store.setTab(id as TeamTab)} onClose={close} actions={actions} testId="team-settings-dialog"
                     right={store.tab === "sessions" ? <ScopeSelect store={store} /> : undefined}>
            {!team && <div className="teams_settings__empty">{t("teams_not_found")}</div>}
            {team && store.tab === "general" && (
                <>
                    <div className="teams_settings__hint">
                        <button className="team_settings__link" data-testid="personas-link" onClick={personas}>{t("ts_personas_link")}</button>
                    </div>
                    <label className="teams_settings__field">
                        <span className="teams_settings__label">{t("teams_name")}</span>
                        <TextInput className="teams_settings__input" testId="team-name" value={store.name} onChange={v => store.setName(v)} />
                    </label>
                    {team.used_in.length > 0 && <div className="teams_settings__hint">{t("ts_used_in").replace("{list}", team.used_in.join(", "))}</div>}
                    <Members store={store} />
                </>
            )}
            {team && store.tab === "models" && <ModelsMatrix store={store} />}
            {team && store.tab === "sessions" && <Sessions store={store} />}
        </DialogFrame>
    );
});
