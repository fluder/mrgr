// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.usage.TeamUsage
import { MeterData } from "./Meter.generated";
import { TokensData } from "./Tokens.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface TeamUsageData {
    day: string;
    by_member: Record<string, MeterData>;
    by_task: Record<string, MeterData>;
    by_requester: Record<string, MeterData>;
    by_member_kind: Record<string, MeterData>;
    by_task_parts: Record<string, Record<string, TokensData>>;
    budget_notes: string[];
}
