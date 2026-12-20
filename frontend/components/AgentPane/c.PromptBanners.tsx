import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { AgentPaneStore } from "./store";

// The two prompt banners of the active session tab: the nearest prompt above the view and the nearest below it.
// Their own observer, so a banner target changing while scrolling re-renders only the banners, not the pane.
export const PromptBanners = observer(function PromptBanners(props: { store: AgentPaneStore; onGo: (index: number) => void }) {
    const { store, onGo } = props;
    const items = store.activeSession?.flat_history ?? [];
    const top = store.topPromptIndex, bottom = store.bottomPromptIndex;
    return (
        <>
            {top !== null && items[top] && (
                <Clickable onClick={() => onGo(top)}>
                    <div className="agent_pane__prompt_banner agent_pane__prompt_banner--top">{items[top].content}</div>
                </Clickable>
            )}
            {bottom !== null && items[bottom] && (
                <Clickable onClick={() => onGo(bottom)}>
                    <div className="agent_pane__prompt_banner agent_pane__prompt_banner--bottom">{items[bottom].content}</div>
                </Clickable>
            )}
        </>
    );
});
