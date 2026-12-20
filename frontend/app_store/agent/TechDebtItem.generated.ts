// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.tech_debt.TechDebtItem

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface TechDebtItemData {
    id: string;
    file: string;
    line: number;
    tag: string;
    description: string;
}
