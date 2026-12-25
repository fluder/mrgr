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
                    // The talker's field shows what the agent uses as chosen; it is saved only on a pick.
                    const talkerModelSelect = (testId: string) => {
                        const status = harness?.status;
                        const loading = status === "unknown" || status === "checking";
                        // Only a successful check vouches for it: a later failed one keeps the old value.
                        const current = status === "ready" ? harness?.current_model ?? "" : "";
                        const shown = model || current;
                        const options = models.map(o => ({ value: o.value, title: o.name }));
                        for (const value of [current, model]) {
                            if (value && !options.some(o => o.value === value)) options.push({ value, title: value });
                        }
                        const failed = status === "error" || status === "unauthenticated";
                        const title = options.find(o => o.value === shown)?.title
                            ?? t(failed && !options.length ? "settings_model_unavailable" : "teams_default");
                        const label = loading ? (
                            <>
                                <span className="agent_pane__tab_spinner agent_pane__model_spinner" />
                                {t("settings_model_loading")}
                            </>
                        ) : title;
                        return (
                            <SelectInput className="teams_settings__select_input" testId={testId} value={shown}
                                    isDisabled={!harness || loading || !options.length}
                                    onChange={v => store.setMember(m, { model: v ?? "" })}
                                    valueContent={label} options={options} />
                        );
                    };
                    const doerModelSelect = (testId: string) => {
                        const value = store.memberValue(m, "doer_model");
                        return (
                        <SelectInput className="teams_settings__select_input" testId={testId} isDisabled={!harness} value={value}
                                onChange={v => store.setMember(m, { doer_model: v ?? "" })}
                                options={[{ value: "", title: t("ts_same_as_talker") },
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
                            {cell(1, talkerModelSelect(`models-model-${m.name}`))}
                            {cell(2, effortSelect(false, `models-effort-${m.name}`))}
                            {cell(3, doerModelSelect(`models-doer-model-${m.name}`))}
                            {cell(4, effortSelect(true, `models-doer-effort-${m.name}`))}
                        </tr>
                    );
                })}</tbody>
            </table>
            <div className="team_settings__note">{t("ts_doer_note")}</div>
        </div>
    );
});
