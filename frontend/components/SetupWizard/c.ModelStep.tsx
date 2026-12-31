import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { AgentSelect, ModelSelect } from "@/components/TeamSettings/c.ModelSelect";
import { MatrixRow } from "@/components/TeamSettings/c.MatrixRow";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { SetupWizardStore } from "./store";

// One agent and model for the whole team, and each member's own if wanted. Applied at Start team.
export const ModelStep = observer(function ModelStep(props: { store: SetupWizardStore }) {
    const { store } = props;
    const harnesses = appStore.agent.session.harnesses?.installed ?? {};
    const team = store.teamChoice;
    const row = (name: string, testId: string, agent: React.ReactNode, model: React.ReactNode) => (
        <MatrixRow key={testId} name={name} testId={testId}
            cells={[{ label: t("wizard_step_agent"), node: agent, wide: true }, { label: t("wizard_step_model"), node: model, wide: true }]} />
    );
    return (
        <>
            <div className="activity_bar__dialog_title">{t("wizard_model_title")}</div>
            <table className="team_settings__models">
                <thead><tr><th /><th>{t("wizard_step_agent")}</th><th>{t("wizard_step_model")}</th></tr></thead>
                <tbody>
                    {row(t("wizard_whole_team"), "wizard-model-team",
                        <AgentSelect harnesses={harnesses} value={team.backend} testId="wizard-team-agent" isDisabled={store.starting}
                            onChange={v => store.setTeamAgent(v)} />,
                        <ModelSelect harness={harnesses[team.backend]} model={team.model} emptyTitle={t("wizard_default_model")} testId="wizard-team-model"
                            isDisabled={store.starting} onChange={v => store.setTeamModel(v)} />)}
                </tbody>
            </table>
            <div className="teams_settings__hint">{t("wizard_change_member")}</div>
            <table className="team_settings__models">
                <tbody>{store.members.map(m => {
                    const pick = store.memberPick(m.key);
                    return row(m.name, `wizard-model-${m.key}`,
                        <AgentSelect harnesses={harnesses} value={pick.backend} emptyTitle={t("wizard_same_as_team")} testId={`wizard-agent-${m.name}`}
                            isDisabled={store.starting} onChange={v => store.setMemberAgent(m.key, v)} />,
                        // With the team's agent the models are that agent's, and "" is the team's model.
                        <ModelSelect harness={harnesses[pick.backend || team.backend]} model={pick.model}
                            emptyTitle={t(pick.backend ? "wizard_default_model" : "wizard_same_as_team")} testId={`wizard-model-${m.name}`}
                            isDisabled={store.starting} onChange={v => store.setMemberModel(m.key, v)} />);
                })}</tbody>
            </table>
            <div>
                <Clickable onClick={() => store.toAgentStep()}>
                    <button className="setup_wizard__text_btn" data-testid="wizard-add-agent" disabled={store.starting}
                            title={store.starting ? t("wizard_starting") : undefined}>{t("wizard_add_agent")}</button>
                </Clickable>
            </div>
        </>
    );
});
