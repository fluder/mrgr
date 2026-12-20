// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.project_team.TeamSettings
import { BudgetData } from "./Budget.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface TeamSettingsData {
    rounds_limit: number;
    idle_alert_seconds: number;
    budget: BudgetData;
}
