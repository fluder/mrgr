import React from "react";
import type { BudgetLineData } from "@/app_store/agent/BudgetLine.generated";
import { t } from "@/i18n";
import { formatTokens, formatTokensExact } from "./usage";
import "./s.team.css";

// One daily budget: label, used/limit bar (ok / warn at 80% / reached at 100%) and the numbers.
export function BudgetBar(props: { label: string; line: BudgetLineData; testId?: string }) {
    const { label, line } = props;
    const pct = line.limit > 0 ? Math.min(100, (line.used / line.limit) * 100) : 0;
    const hint = t("team_budget_hint")
        .replace("{used}", formatTokensExact(line.used))
        .replace("{limit}", formatTokensExact(line.limit));
    return (
        <div className={`budget_bar budget_bar--${line.state}`} title={hint} data-testid={props.testId}>
            <span className="budget_bar__label">{label}</span>
            <span className="budget_bar__track"><span className="budget_bar__fill" style={{ width: `${pct}%` }} /></span>
            <span className="budget_bar__value">{formatTokens(line.used)} / {formatTokens(line.limit)}</span>
        </div>
    );
}
