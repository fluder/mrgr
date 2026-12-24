import type { TokensData } from "@/app_store/agent/Tokens.generated";
import type { BudgetLineData } from "@/app_store/agent/BudgetLine.generated";
import type { BudgetStatusData } from "@/app_store/agent/BudgetStatus.generated";
import type { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import { t } from "@/i18n";

// Compact token count for meters: 950, 1.2k, 60k, 3.4M.
export function formatTokens(n: number): string {
    const short = (v: number, unit: string) => `${v < 10 ? (Math.round(v * 10) / 10) : Math.round(v)}${unit}`;
    if (n < 1000) return String(n);
    if (n < 999_500) return short(n / 1000, "k");
    return short(n / 1_000_000, "M");
}

// Exact count for tooltips: 60,391.
export const formatTokensExact = (n: number) => n.toLocaleString();

// Sum of meters (e.g. the whole team from by_member), guardrails by kind included.
export function sumTokens(list: TokensData[]): TokensData {
    const sum: TokensData = { input: 0, output: 0, cache_read: 0, cache_write: 0, total: 0, turns: 0, estimated_turns: 0, guardrails: { total: 0, by_kind: {} } };
    for (const tokens of list) {
        sum.input += tokens.input;
        sum.output += tokens.output;
        sum.cache_read += tokens.cache_read;
        sum.cache_write += tokens.cache_write;
        sum.total += tokens.total;
        sum.turns += tokens.turns;
        sum.estimated_turns += tokens.estimated_turns;
        sum.guardrails.total += tokens.guardrails.total;
        for (const [kind, n] of Object.entries(tokens.guardrails.by_kind))
            sum.guardrails.by_kind[kind] = (sum.guardrails.by_kind[kind] ?? 0) + n;
    }
    return sum;
}

// The two counters the team budget limits: cached = read from the prompt cache; non-cached = the rest
// (input, output, cache writes; estimated turns count fully here). Same rule as the backend's Tokens.
export const splitTokens = (tokens: TokensData) => ({ cached: tokens.cache_read, nonCached: Math.max(0, tokens.total - tokens.cache_read) });

export const ZERO_TOKENS: TokensData = sumTokens([]);

export const isEstimated = (tokens: TokensData) => tokens.estimated_turns > 0;

// The backend resets "today" only at the first record of a new UTC day, so a stale day means 0 today.
export const isCurrentDay = (day: string) => day === new Date().toISOString().slice(0, 10);

// Today's budget lines (the team's cached / non-cached limits + requesters with a limit); none while the backend's day is stale.
export function budgetToday(budget: BudgetStatusData | null | undefined): { cached: BudgetLineData | null; nonCached: BudgetLineData | null; byRequester: [string, BudgetLineData][] } {
    if (!budget || !isCurrentDay(budget.day)) return { cached: null, nonCached: null, byRequester: [] };
    return { cached: budget.team_cached, nonCached: budget.team_non_cached, byRequester: Object.entries(budget.by_requester) };
}

// The name of a linked project, by its party "project:<key>".
export const projectName = (team: ProjectTeamStore, party: string) => team.project_names?.[party] || t("team_other_project");

// Who a turn or budget was for: you, mrgr, a Telegram person, a linked project or a member.
export function requesterName(team: ProjectTeamStore, party: string): string {
    if (party === "user") return t("team_you");
    if (party === "mrgr") return "mrgr";
    if (party.startsWith("tg:")) return `${team.telegram_people?.[party] || party} · Telegram`;
    if (party.startsWith("project:")) {
        const name = team.project_names?.[party];  // may equal the own "mrgr" row
        return name ? t("team_usage_project").replace("{name}", name) : projectName(team, party);
    }
    return team.members.find(m => m.member_id === party)?.name ?? party;
}
