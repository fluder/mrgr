import React, { useEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { scrollSideways } from "@/components/toolkit/Tabs/scrollSideways";
import { t } from "@/i18n";
import { AgentToolsStore } from "./store";
import { BrowserCard } from "./c.BrowserCard";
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
    const browsers = store.browsers;
    const folded = store.folded;
    const { ref, more, measure } = useMoreToTheRight(browsers.length, folded);
    const size = folded ? " agent_tools--folded" : "";
    if (browsers.length === 0) return store.held ? <div className={`agent_tools${size}`} /> : null;
    const foldTitle = t(folded ? "agent_tools_unfold" : "agent_tools_fold");
    return (
        <div className={`agent_tools${size}${store.slide ? " agent_tools--slide" : ""}`} data-testid="agent-tools">
            {/* keyed: each tab starts at its first card */}
            <div key={props.tab} ref={ref} onScroll={measure} onWheel={scrollSideways} className={`agent_tools__strip${more ? " agent_tools__strip--more" : ""}`}>
                {browsers.map(b => <BrowserCard key={b.id} store={store} browser={b} folded={folded} />)}
            </div>
            <Clickable onClick={() => store.toggleFolded()}>
                <button className="agent_tools__fold" title={foldTitle} aria-label={foldTitle} aria-expanded={!folded}>
                    <Icon name={folded ? "chevron-up" : "chevron-down"} />
                </button>
            </Clickable>
        </div>
    );
});
