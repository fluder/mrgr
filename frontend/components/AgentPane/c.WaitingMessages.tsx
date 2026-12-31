import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { AgentSessionStore } from "@/app_store/agent/AgentSession.generated";
import { AttachmentList } from "./attachments";
import { t } from "@/i18n";
import "./s.waiting_messages.css";
import { Icon } from "@/components/toolkit/Icon";

// Messages sent during a running turn, not delivered yet. They go to the agent as one prompt
// at the next tool boundary or the turn's end; the x takes one back.
export const WaitingMessages = observer(function WaitingMessages(props: { session: AgentSessionStore | null }) {
    const items = props.session?.waiting_messages ?? [];
    if (items.length === 0) return null;
    return (
        <div className="waiting_messages" data-testid="waiting-messages">
            {items.map(m => (
                <div key={m.id} className="waiting_messages__item" data-testid="waiting-message">
                    <span className="waiting_messages__spinner" title={t("agent_waiting")} />
                    <div className="waiting_messages__body">
                        <div className="waiting_messages__text">{m.text}</div>
                        <AttachmentList items={m.attachments} />
                    </div>
                    <Clickable onClick={() => props.session?.remove_waiting_message(m.id)}>
                        <button className="waiting_messages__remove" title={t("agent_waiting_remove")}><Icon name="x" line /></button>
                    </Clickable>
                </div>
            ))}
        </div>
    );
});
