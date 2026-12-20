// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.budget.Budget

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface BudgetData {
    daily_limit_cached: number;
    daily_limit_non_cached: number;
    requester_limits: Record<string, number>;
    default_requester_limit: number;
    notify: string[];
    warn_percent: number;
}
