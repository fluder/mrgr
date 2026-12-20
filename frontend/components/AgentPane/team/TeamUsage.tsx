import React from "react";
import { observer } from "mobx-react-lite";
import { Dialog } from "@/components/toolkit/Dialog";
import { AgentPaneStore } from "../store";
import type { MeterData } from "@/app_store/agent/Meter.generated";
import type { TokensData } from "@/app_store/agent/Tokens.generated";
import { t } from "@/i18n";
import { budgetToday, formatTokens, formatTokensExact, isCurrentDay, isEstimated, requesterName, splitTokens, sumTokens, ZERO_TOKENS } from "./usage";
import { BudgetBar } from "./BudgetBar";
import "./s.team.css";

// Team token usage: three tables (by member, by task, by requester), today and total.
export const TeamUsage = observer(function TeamUsage(props: { store: AgentPaneStore }) {
    const { store } = props;
    const team = store.team;
    if (!team) return null;
    const usage = team.usage;
    // A stale day means no turn yet today: show today as zero.
    const current = !!usage && isCurrentDay(usage.day);
    const memberName = (id: string) => team.members.find(m => m.member_id === id)?.name ?? id;
    const requesterLabel = (party: string) => requesterName(team, party);
    // by_member_kind keys: "<member id>:talker" | "<member id>:doer"
    const kindLabel = (key: string) => {
        const at = key.lastIndexOf(":");
        return `${memberName(key.slice(0, at))} · ${t(key.slice(at + 1) === "doer" ? "team_usage_doer" : "team_usage_talker")}`;
    };
    const budget = budgetToday(team.budget);
    const taskName = (id: string) => id ? `#${id}` : t("team_usage_no_task");
    const empty = !usage || Object.keys(usage.by_member).length === 0;
    return (
        <Dialog title={t("team_usage")} onClose={() => store.setUsageOpen(false)}>
            <div className="team_usage" data-testid="team-usage">
                {(budget.cached || budget.nonCached || budget.byRequester.length > 0) && (
                    <div className="team_usage__section" data-testid="usage-budget">
                        <div className="activity_bar__settings_section_title">{t("team_dialog_budget")}</div>
                        {budget.cached && <BudgetBar label={t("team_dialog_budget_team_cached")} line={budget.cached} testId="budget-bar-team-cached" />}
                        {budget.nonCached && <BudgetBar label={t("team_dialog_budget_team_non_cached")} line={budget.nonCached} testId="budget-bar-team-non-cached" />}
                        {budget.byRequester.map(([party, line]) => (
                            <BudgetBar key={party} label={requesterLabel(party)} line={line} testId={`budget-bar-${party}`} />
                        ))}
                    </div>
                )}
                {empty ? <div className="teams_settings__empty">{t("team_usage_empty")}</div> : (
                    <>
                        <UsageTable title={t("team_usage_by_member")} meters={usage.by_member} label={memberName} current={current} testId="usage-by-member" overhead />
                        {Object.keys(usage.by_member_kind).length > 0 && (
                            <UsageTable title={t("team_usage_by_kind")} meters={usage.by_member_kind} label={kindLabel} current={current} testId="usage-by-kind" />
                        )}
                        <UsageTable title={t("team_usage_by_task")} meters={usage.by_task} label={taskName} current={current} testId="usage-by-task" />
                        <UsageTable title={t("team_usage_by_requester")} meters={usage.by_requester} label={requesterLabel} current={current} testId="usage-by-requester" />
                        <div className="team_usage__note">{t("team_usage_note")}</div>
                    </>
                )}
            </div>
        </Dialog>
    );
});

// overhead: add today's mrgr overhead column (text mrgr injects) and a whole-team row; used by the member table.
function UsageTable(props: { title: string; meters: Record<string, MeterData>; label: (key: string) => string; current: boolean; testId: string; overhead?: boolean }) {
    const { title, meters, label, current, overhead } = props;
    const todayOf = (meter: MeterData) => current ? meter.today : ZERO_TOKENS;
    // Most spent first by Today (the first column), then by Total.
    const rows = Object.entries(meters).sort(([, a], [, b]) =>
        todayOf(b).total - todayOf(a).total || b.total.total - a.total.total);
    const team = overhead && rows.length > 1
        ? { today: sumTokens(rows.map(([, m]) => todayOf(m))), total: sumTokens(rows.map(([, m]) => m.total)) }
        : null;
    return (
        <div className="team_usage__section">
            <div className="activity_bar__settings_section_title">{title}</div>
            <table className="team_usage__table" data-testid={props.testId}>
                <thead>
                    <tr>
                        <th />
                        <th className="team_usage__num">{t("team_usage_today")}</th>
                        <th className="team_usage__num">{t("team_usage_turns")}</th>
                        {overhead && <th className="team_usage__num" title={t("team_usage_overhead_hint")}>{t("team_usage_overhead")}</th>}
                        <th className="team_usage__num">{t("team_usage_total")}</th>
                        <th className="team_usage__num">{t("team_usage_turns")}</th>
                    </tr>
                </thead>
                <tbody>
                    {rows.map(([key, meter]) => (
                        <Row key={key} name={label(key)} today={todayOf(meter)} total={meter.total} overhead={overhead} />
                    ))}
                </tbody>
                {team && (
                    <tfoot>
                        <Row name={t("team_dialog_budget_team")} today={team.today} total={team.total} overhead testId="usage-team-row" />
                    </tfoot>
                )}
            </table>
        </div>
    );
}

function Row(props: { name: string; today: TokensData; total: TokensData; overhead?: boolean; testId?: string }) {
    const { today, total } = props;
    return (
        <tr data-testid={props.testId}>
            <td className="team_usage__name">{props.name}</td>
            <Cell tokens={today} />
            <td className="team_usage__num">{today.turns}</td>
            {props.overhead && <OverheadCell tokens={today} />}
            <Cell tokens={total} />
            <td className="team_usage__num">{total.turns}</td>
        </tr>
    );
}

// mrgr overhead (estimated tokens of the text mrgr injected), compact; tooltip = breakdown by kind, largest first.
function OverheadCell(props: { tokens: TokensData }) {
    const { total, by_kind } = props.tokens.guardrails;
    const kinds = Object.entries(by_kind)
        .sort(([, a], [, b]) => b - a)
        .map(([kind, n]) => `${kind.split("_").join(" ")} ${formatTokensExact(n)}`);
    return (
        <td className="team_usage__num team_usage__num--overhead" title={[t("team_usage_overhead_hint"), ...kinds].join("\n")}>
            {total ? formatTokens(total) : ""}
        </td>
    );
}

// Cached / non-cached tokens, compact; "~" when some turns were estimated (the harness reported no usage; counted as non-cached).
function Cell(props: { tokens: TokensData }) {
    const { tokens } = props;
    const estimated = isEstimated(tokens);
    const split = splitTokens(tokens);
    const hint = t("team_usage_cell_hint")
        .replace("{input}", formatTokensExact(tokens.input))
        .replace("{output}", formatTokensExact(tokens.output))
        .replace("{cache_read}", formatTokensExact(tokens.cache_read))
        .replace("{cache_write}", formatTokensExact(tokens.cache_write))
        .replace("{total}", formatTokensExact(tokens.total));
    return (
        <td className={`team_usage__num${estimated ? " team_usage__num--estimated" : ""}`}
            title={estimated ? `${hint}\n${t("team_usage_estimated").replace("{n}", String(tokens.estimated_turns))}` : hint}>
            {formatTokens(split.cached)} / {estimated ? "~" : ""}{formatTokens(split.nonCached)}
        </td>
    );
}
