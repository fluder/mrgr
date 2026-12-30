import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { scrollSideways } from "@/components/toolkit/Tabs/scrollSideways";
import { t } from "@/i18n";
import { AgentToolsStore } from "./store";
import { BrowserCard } from "./c.BrowserCard";
import { TextCard } from "./c.TextCard";
import "./s.tools.css";

// Fades the right edge of the strip while more cards wait there.
function useMoreToTheRight(count: number, folded: boolean) {
    const ref = useRef<HTMLDivElement>(null);
    const [more, setMore] = useState(false);
    const measure = () => {
        const el = ref.current;
        if (el) setMore(el.scrollLeft + el.clientWidth < el.scrollWidth - 1);
    };
    useEffect(() => {
        const el = ref.current;
        if (!el) return;
        const ro = new ResizeObserver(measure);  // also reports once on observe
        ro.observe(el);
        return () => ro.disconnect();
    }, [count === 0]);
    useEffect(measure, [count, folded]);
    return { ref, more, measure };
}

export const AgentTools = observer(function AgentTools(props: { store: AgentToolsStore; tab: string }) {
    const store = props.store;
    const cards = store.cards;
    const folded = store.folded;
    const { ref, more, measure } = useMoreToTheRight(cards.length, folded);
    const size = folded ? " agent_tools--folded" : "";
    const motion = store.rowMotion;
    const moving = store.coming.size + store.leaving.size > 0;
    // In a hidden pane no animation runs, so none would end: it would play when the pane shows.
    useLayoutEffect(() => {
        if (moving && ref.current?.offsetParent === null) store.settle();
    });
    if (cards.length === 0) return null;
    const foldTitle = t(folded ? "agent_tools_unfold" : "agent_tools_fold");
    return (
        <div className={`agent_tools${size}${motion ? ` agent_tools--${motion}` : ""}`} data-testid="agent-tools"
             onAnimationEnd={e => { if (e.target === e.currentTarget) store.settle(); }}>
            {/* keyed: each tab starts at its first card */}
            <div key={props.tab} ref={ref} onScroll={measure} onWheel={scrollSideways} className={`agent_tools__strip${more ? " agent_tools__strip--more" : ""}`}>
                {cards.map(c => {
                    // When the row itself opens or closes, its cards stand still in it.
                    const move = motion ? undefined : store.leaving.has(c.id) ? "leaving" : store.coming.has(c.id) ? "coming" : undefined;
                    return c.kind === "browser"
                        ? <BrowserCard key={c.id} store={store} browser={c.source} folded={folded} motion={move} />
                        : <TextCard key={c.id} store={store} card={c} folded={folded} motion={move} />;
                })}
            </div>
            <Clickable onClick={() => store.toggleFolded()}>
                <button className="agent_tools__fold" title={foldTitle} aria-label={foldTitle} aria-expanded={!folded}>
                    <Icon name={folded ? "chevron-up" : "chevron-down"} />
                </button>
            </Clickable>
        </div>
    );
});
