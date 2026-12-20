import React from "react";
import { container } from "@/utils/mobx";
import { ActivityBarStore } from "./store";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";

export const SetupAgentModal = container((props: { store: ActivityBarStore }) => {
    const store = props.store;

    const [copied, setCopied] = React.useState(false);
    React.useEffect(() => {
        if (!copied) return;
        const timer = window.setTimeout(() => setCopied(false), 1500);
        return () => window.clearTimeout(timer);
    }, [copied]);

    if (!store.isSetupAgentModalOpen) return null;

    const selectAll = (e: React.MouseEvent | React.FocusEvent) => {
        const el = e.currentTarget as HTMLElement;
        const sel = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(el);
        sel?.removeAllRanges();
        sel?.addRange(range);
    };
    const copy = () => {
        navigator.clipboard.writeText(store.agentRunCommand).then(() => setCopied(true)).catch(() => {});
    };

    return (
        <div className="activity_bar__dialog_overlay" onMouseDown={() => store.closeSetupAgentModal()}>
            <div className="activity_bar__dialog activity_bar__setup_agent_modal" onMouseDown={e => e.stopPropagation()}>
                <div className="activity_bar__dialog_title">{t("setup_agent_title")}</div>

                <div className="activity_bar__dialog_body">
                    <div className="activity_bar__setup_step_desc">{t("setup_agent_run_desc")}</div>
                    <pre className="activity_bar__setup_code activity_bar__setup_code--block" tabIndex={0} onClick={selectAll} onFocus={selectAll}>{store.agentRunCommand}</pre>
                    <div className="activity_bar__setup_note">{t("setup_agent_security")}</div>
                </div>

                <div className="activity_bar__dialog_actions">
                    <Clickable onClick={copy}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{copied ? t("setup_agent_copied") : t("setup_agent_copy")}</button>
                    </Clickable>
                    <Clickable onClick={() => store.closeSetupAgentModal()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create">{t("setup_agent_close")}</button>
                    </Clickable>
                </div>
            </div>
        </div>
    );
}, ActivityBarStore);
