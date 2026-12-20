// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.usage.Tokens
import { GuardrailsData } from "./Guardrails.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface TokensData {
    input: number;
    output: number;
    cache_read: number;
    cache_write: number;
    total: number;
    turns: number;
    estimated_turns: number;
    guardrails: GuardrailsData;
}
