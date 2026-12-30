import React, { useEffect, useRef } from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon, type IconName } from "@/components/toolkit/Icon";
import { AgentToolsStore } from "./store";

// Tells the store while the element is on screen: also reports a closed pane and a card scrolled out of the row.
export function useSeen(store: AgentToolsStore, id: string) {
    const ref = useRef<HTMLSpanElement>(null);
    useEffect(() => {
        const el = ref.current;
        if (!el) return;
        const io = new IntersectionObserver(
            (entries) => store.setSeen(id, entries[entries.length - 1].intersectionRatio > 0),
            { threshold: [0, 0.01] },
        );
        io.observe(el);
        return () => { io.disconnect(); store.setSeen(id, false); };
    }, [store, id]);
    return ref;
}

export type CardMotion = "coming" | "leaving";

// A card of the row: icon, name, state, and below them (unfolded) its screen.
export function ToolCard(props: { store: AgentToolsStore; id: string; motion?: CardMotion; icon: IconName; name: string; title?: string; folded: boolean; onClick: () => void; state?: React.ReactNode; children: React.ReactNode }) {
    const { store, id, motion, icon, name, folded, state } = props;
    return (
        <Clickable onClick={props.onClick}>
            <button className={`agent_tools__card${folded ? " agent_tools__card--folded" : ""}${motion ? ` agent_tools__card--${motion}` : ""}`} title={props.title ?? name} data-testid="agent-tool-card"
                    onAnimationEnd={e => { if (e.target === e.currentTarget) store.settle(id); }}>
                <span className="agent_tools__head">
                    <Icon name={icon} />
                    <span className="agent_tools__name">{name}</span>
                    {state}
                </span>
                {!folded && props.children}
            </button>
        </Clickable>
    );
}
