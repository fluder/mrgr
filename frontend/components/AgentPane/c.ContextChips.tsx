import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import type { ContextRef } from "@/app_store/state";
import { KIND_ORDER, kindInfo } from "@/app_store/context_kinds";
import type { ContextKind } from "@/app_store/context_kinds";
import type { ContextRefData } from "@/app_store/agent/ContextRef.generated";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import { Icon } from "@/components/toolkit/Icon";

// The files and sessions shared with the next message, the same chips for a regular session and a member chat.
// What is attached to the next prompt: one chip per item, whatever its kind. A single dashed chip
// follows the active item of any kind; with 2+ chips nothing follows. Clicking the name pins it
// (it stays even when alone), x drops it.
export const ContextChips = observer(() => {
    const state = appStore.state;
    const refs = [...state.contextRefs].sort((a, b) => KIND_ORDER.indexOf(a.type) - KIND_ORDER.indexOf(b.type));
    if (refs.length === 0) return null;
    return (
        <div className="agent_pane__context_chips">
            {refs.map((ref: ContextRef) => {
                const info = kindInfo(ref.type);
                return (
                    <div
                        key={`${ref.type}:${ref.env ?? ""}:${ref.id}`}
                        className={"agent_pane__context_bar" + (ref.pinned ? " agent_pane__context_bar--pinned" : "")}
                        title={info.title(ref)}
                    >
                        <span className="agent_pane__context_icon"><Icon name={info.icon} line /></span>
                        <Clickable onClick={() => state.toggleContextPinned(ref)}>
                            <span className="agent_pane__context_name" title={ref.pinned ? t("agent_context_unpin") : t("agent_context_pin")}>{ref.label || ref.id}</span>
                        </Clickable>
                        <Clickable onClick={() => state.dismissContextRef(ref)}>
                            <button className="agent_pane__context_dismiss" title={t("agent_context_remove")}><Icon name="x" line /></button>
                        </Clickable>
                    </div>
                );
            })}
        </div>
    );
});

// Context a sent message carried (read-only chips); nothing for messages sent without any.
export function SentContext(props: { files: string[]; refs: ContextRefData[] }) {
    const { files, refs } = props;
    if (files.length === 0 && refs.length === 0) return null;
    return (
        <div className="agent_pane__context_chips agent_pane__context_chips--sent">
            {files.map(p => (
                <div key={p} className="agent_pane__context_bar" title={p}>
                    <span className="agent_pane__context_icon">@</span>
                    <span className="agent_pane__context_name">{p.split("/").filter(Boolean).pop()}</span>
                </div>
            ))}
            {refs.map(r => (
                <div key={`${r.type}:${r.id}`} className="agent_pane__context_bar" title={`${r.type} ${r.id}`}>
                    <span className="agent_pane__context_icon"><Icon name={kindInfo(r.type as ContextKind).icon} line /></span>
                    <span className="agent_pane__context_name">{r.label || r.id}</span>
                </div>
            ))}
        </div>
    );
}
