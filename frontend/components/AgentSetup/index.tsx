import React from "react";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { AgentRunCommand, AgentSecurityNote } from "@/components/AgentRunCommand";
import { agentCommandStore } from "@/components/AgentRunCommand/store";
import { t } from "@/i18n";
import { AgentSetupStore } from "./store";
import "./s.agent_setup.css";

const DOCS_URL = "https://github.com/fluder/mrgr/blob/main/docs";
const UBUNTU_STEPS_URL = `${DOCS_URL}/getting-started.md#ubuntu-2310-and-newer-allow-the-sandbox`;
const SECURITY_URL = `${DOCS_URL}/security.md`;

const DocsLink = (props: { href: string; children: React.ReactNode }) => (
    <a className="agent_setup__link" href={props.href} target="_blank" rel="noreferrer">{props.children}</a>
);

const SetupSteps = observer(() => <>
    <div className="agent_setup__note">
        {t("agent_setup_needs").replace("{engine}", agentCommandStore.engineName)}<br />
        {t("agent_setup_ubuntu")} <DocsLink href={UBUNTU_STEPS_URL}>{t("agent_setup_ubuntu_link")}</DocsLink>.
    </div>
    <AgentRunCommand buttonLabel={t("agent_setup_copy")} />
    <div className="agent_setup__note">
        {t("agent_setup_token_note")}
        <AgentSecurityNote on={t("agent_setup_security")} off={t("agent_setup_security_off")}>
            {" "}<DocsLink href={SECURITY_URL}>{t("agent_setup_security_link")}</DocsLink>.
        </AgentSecurityNote>
    </div>
</>);

// Shown instead of the Projects page, and over an open project, while there is no agent.
export const AgentSetup = container((props: { store: AgentSetupStore }) => {
    const store = props.store;

    return (
        <div className="agent_setup">
            <div className="agent_setup__inner">
                <div className="agent_setup__title">{t(store.isOffline ? "agent_setup_offline_title" : "agent_setup_title")}</div>
                <div className="agent_setup__text">{t(store.isOffline ? "agent_setup_offline_intro" : "agent_setup_intro")}</div>

                {store.isOffline ? <>
                    <AgentRunCommand command={`${agentCommandStore.engine} start mrgr-agent`} buttonLabel={t("agent_setup_copy")} />
                    <div className="agent_setup__note">
                        {t("agent_setup_logs")} <code className="agent_setup__code">{agentCommandStore.engine} logs mrgr-agent</code>.
                    </div>
                    <button className="agent_setup__fold" aria-expanded={store.isSetupOpen} onClick={() => store.toggleSetup()}>
                        <svg className="agent_setup__chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                            <path d="M9 6l6 6-6 6" />
                        </svg>
                        {t("agent_setup_again")}
                    </button>
                    {store.isSetupOpen && <div className="agent_setup__folded"><SetupSteps /></div>}
                </> : <SetupSteps />}

                <div className="agent_setup__waiting" role="status">
                    <span className="agent_setup__spinner" />
                    <div>
                        <div className="agent_setup__text">{t(store.isOpening ? "agent_setup_opening" : "agent_setup_waiting")}</div>
                        {!store.isOpening && (
                            <div className="agent_setup__note">{t(store.isOffline ? "agent_setup_waiting_again" : "agent_setup_waiting_first")}</div>
                        )}
                    </div>
                </div>
            </div>
        </div>
    );
}, AgentSetupStore);
