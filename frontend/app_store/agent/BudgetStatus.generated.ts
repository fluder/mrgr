// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.budget.BudgetStatus
import { BudgetLineData } from "./BudgetLine.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface BudgetStatusData {
    day: string;
    team_cached: BudgetLineData | null;
    team_non_cached: BudgetLineData | null;
    by_requester: Record<string, BudgetLineData>;
}
