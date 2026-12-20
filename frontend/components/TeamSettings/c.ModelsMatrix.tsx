import React from "react";
import { observer } from "mobx-react-lite";
import { t } from "@/i18n";
import { TeamSettingsStore } from "./store";
import "./s.team_settings.css";
import { SelectInput } from "@/components/toolkit/SelectInput";

// One row per member: harness, talker model + effort, doer model + effort ("" = the talker's).
const LINE_LABEL: Record<number, string> = { 0: "ts_line_harness", 1: "ts_line_talker", 3: "ts_line_doer" };

export const ModelsMatrix = observer(function ModelsMatrix(props: { store: TeamSettingsStore }) {
    const { store } = props;
    const team = store.team;
    if (!team) return null;
    const heads = ["ts_col_harness", "ts_col_talker_model", "ts_col_talker_effort", "ts_col_doer_model", "ts_col_doer_effort"];
    return (
        <div className="activity_bar__settings_section">
            <div className="teams_settings__hint">{t("ts_models_hint")}</div>
            <table className="team_settings__models" data-testid="models-matrix">
                <thead><tr><th />{heads.map(h => <th key={h}>{t(h as any)}</th>)}</tr></thead>
                <tbody>{team.members.map(m => {
                    const backend = store.memberValue(m, "backend");
                    const harness = backend ? store.harnesses[backend] : null;
                    const model = store.memberValue(m, "model");
                    const effort = store.memberValue(m, "effort");
                    const models = harness?.models ?? [];
                    const efforts = harness?.efforts ?? [];
                    const cell = (i: number, node: React.ReactNode, wide = false) => (
                        <React.Fragment key={i}>
                            {LINE_LABEL[i] && <td className="team_settings__models_label">{t(LINE_LABEL[i] as any)}</td>}
                            <td className={wide ? "team_settings__models_wide" : undefined}>{node}</td>
                        </React.Fragment>
                    );
                    const modelSelect = (doer: boolean, testId: string) => {
                        const key = doer ? "doer_model" : "model";
                        const value = doer ? store.memberValue(m, "doer_model") : model;
                        return (
                        <SelectInput className="teams_settings__select_input" testId={testId} isDisabled={!harness} value={value}
                                onChange={v => store.setMember(m, { [key]: v ?? "" })}
                                options={[{ value: "", title: t(doer ? "ts_same_as_talker" : "teams_default") },
                                    ...models.map(o => ({ value: o.value, title: o.name })),
                                    ...(value && !models.some(o => o.value === value) ? [{ value, title: value }] : [])]} />
                    ); };
                    const effortSelect = (doer: boolean, testId: string) => {
                        const key = doer ? "doer_effort" : "effort";
                        const value = doer ? store.memberValue(m, "doer_effort") : effort;
                        return (
                        <SelectInput className="teams_settings__select_input" testId={testId} isDisabled={!harness} value={value}
                                onChange={v => store.setMember(m, { [key]: v ?? "" })}
                                options={[{ value: "", title: t(doer ? "ts_same_as_talker" : "teams_default") },
                                    ...efforts.map(o => ({ value: o.value, title: o.name })),
                                    ...(value && !efforts.some(o => o.value === value) ? [{ value, title: value }] : [])]} />
                    ); };
                    return (
                        <tr key={m.id}>
                            <td className="team_settings__models_name">{store.memberValue(m, "name")}</td>
                            {cell(0, (
                                <SelectInput className="teams_settings__select_input" testId={`models-harness-${m.name}`} value={backend}
                                        onChange={v => store.setBackend(m, v ?? "")}
                                        options={[{ value: "", title: t("teams_choose_agent") }, ...Object.entries(store.harnesses).map(([id, h]) => ({ value: id, title: h.info.name }))]} />
                            ), true)}
                            {cell(1, modelSelect(false, `models-model-${m.name}`))}
                            {cell(2, effortSelect(false, `models-effort-${m.name}`))}
                            {cell(3, modelSelect(true, `models-doer-model-${m.name}`))}
                            {cell(4, effortSelect(true, `models-doer-effort-${m.name}`))}
                        </tr>
                    );
                })}</tbody>
            </table>
            <div className="team_settings__note">{t("ts_doer_note")}</div>
        </div>
    );
});
