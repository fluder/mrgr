import React from "react";
import { observer } from "mobx-react-lite";
import { AgentList } from "@/components/ActivityBar/AgentsSettings";
import { t } from "@/i18n";
import { OFFERED_AGENTS, SetupWizardStore } from "./store";

// The rows and the Install agent select are those of Settings > Agents.
export const AgentStep = observer(function AgentStep(props: { store: SetupWizardStore }) {
    const { store } = props;
    return (
        <>
            <div className="activity_bar__dialog_title">{t("wizard_agent_title")}</div>
            <div className="setup_wizard__agents">
                <AgentList offer={OFFERED_AGENTS} onInstalling={id => store.setInstalling(id)} />
            </div>
            {/* "Ready" says that the agent starts, not that its login works. */}
            {store.agentReady && <div className="teams_settings__hint">{t("wizard_sign_in_hint")}</div>}
        </>
    );
});
