// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.context_ref.ContextRef
import { ContextRefType } from "./ContextRefType.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface ContextRefData {
    type: ContextRefType;
    id: string;
    env: string | null;
    label: string | null;
}
