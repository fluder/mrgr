import React from "react";
import { container } from "@/utils/mobx";
import { ActivityBarStore } from "./store";
import { Clickable } from "@/components/toolkit/Clickable";
import { AgentMachineNeeds, AgentRunCommand, AgentSecurityNote } from "@/components/AgentRunCommand";
import { t } from "@/i18n";

export const SetupAgentModal = container((props: { store: ActivityBarStore }) => {
    const store = props.store;

    if (!store.isSetupAgentModalOpen) return null;

    return (
        <div className="activity_bar__dialog_overlay" data-input-component="setup-agent" data-input-focus="move" onMouseDown={() => store.closeSetupAgentModal()}>
            <div className="activity_bar__dialog activity_bar__setup_agent_modal" onMouseDown={e => e.stopPropagation()}>
                <div className="activity_bar__dialog_title">{t("setup_agent_title")}</div>

                <div className="activity_bar__dialog_body">
                    <div className="activity_bar__setup_step_desc">
                        <AgentMachineNeeds>{t("setup_agent_run_desc")}</AgentMachineNeeds>
                    </div>
                    <AgentRunCommand />
                    <div className="activity_bar__setup_note">{t("setup_agent_token_note")}</div>
                    <div className="activity_bar__setup_note">
                        <AgentSecurityNote on={t("setup_agent_security")} off={t("setup_agent_security_off")} />
                    </div>
                </div>

                <div className="activity_bar__dialog_actions">
                    <Clickable onClick={() => store.closeSetupAgentModal()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create">{t("setup_agent_close")}</button>
                    </Clickable>
                </div>
            </div>
        </div>
    );
}, ActivityBarStore);
