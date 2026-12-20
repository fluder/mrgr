import React from "react";
import { observer } from "mobx-react-lite";
import { t } from "@/i18n";
import "./s.context_usage.css";

const R = 7;
const CIRC = 2 * Math.PI * R;

// Round progress icon: how full the session's context window is. Renders nothing until the harness
// has reported both numbers.
export const ContextUsage = observer(function ContextUsage(props: { session?: { context_used: number | null; context_window: number | null } | null }) {
    const used = props.session?.context_used;
    const size = props.session?.context_window;
    if (used == null || size == null || size <= 0) return null;
    const ratio = Math.max(0, Math.min(1, used / size));
    const percent = Math.round((used / size) * 100);
    const fmt = (n: number) => n.toLocaleString();
    const title = t("context_usage_tooltip")
        .replace("{used}", fmt(used)).replace("{window}", fmt(size)).replace("{percent}", String(percent));
    return (
        <span className={`context_usage${ratio >= 0.9 ? " context_usage--high" : ""}`} title={title} data-testid="context-usage">
            <svg style={{ width: "1.125rem", height: "1.125rem" }} viewBox="0 0 20 20">
                <circle className="context_usage__track" cx="10" cy="10" r={R} />
                <circle className="context_usage__fill" cx="10" cy="10" r={R}
                    strokeDasharray={`${CIRC * ratio} ${CIRC}`} transform="rotate(-90 10 10)" />
            </svg>
        </span>
    );
});
