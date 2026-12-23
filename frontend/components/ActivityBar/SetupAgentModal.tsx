import React from "react";
import { container } from "@/utils/mobx";
import { ActivityBarStore } from "./store";
import { Clickable } from "@/components/toolkit/Clickable";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { t } from "@/i18n";

export const SetupAgentModal = container((props: { store: ActivityBarStore }) => {
    const store = props.store;

    const [copyFailed, setCopyFailed] = React.useState(false);
    React.useEffect(() => setCopyFailed(false), [store.isSetupAgentModalOpen]);

    if (!store.isSetupAgentModalOpen) return null;

    const selectAll = (e: React.MouseEvent | React.FocusEvent) => {
        const el = e.currentTarget as HTMLElement;
        const sel = window.getSelection();
        const range = document.createRange();
        range.selectNodeContents(el);
        sel?.removeAllRanges();
        sel?.addRange(range);
    };

    return (
        <div className="activity_bar__dialog_overlay" onMouseDown={() => store.closeSetupAgentModal()}>
            <div className="activity_bar__dialog activity_bar__setup_agent_modal" onMouseDown={e => e.stopPropagation()}>
                <div className="activity_bar__dialog_title">{t("setup_agent_title")}</div>

                <div className="activity_bar__dialog_body">
                    <div className="activity_bar__setup_step_desc">{t("setup_agent_run_desc")}</div>
                    <div className="activity_bar__setup_command">
                        <pre className="activity_bar__setup_code activity_bar__setup_code--block rr-mask" tabIndex={0} onClick={selectAll} onFocus={selectAll}>{store.agentShownCommand}</pre>
                        <CopyButton text={() => store.agentCommandToCopy()} onResult={ok => setCopyFailed(!ok)} />
                    </div>
                    {copyFailed && <div className="activity_bar__setup_error" role="alert">{t("setup_agent_copy_failed")}</div>}
                    <div className="activity_bar__setup_note">{t("setup_agent_token_note")}</div>
                    <div className="activity_bar__setup_note">{t("setup_agent_security")}</div>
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
