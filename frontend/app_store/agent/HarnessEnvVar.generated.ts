// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.harness.HarnessEnvVar

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface HarnessEnvVarData {
    name: string;
    kind: string;
    secret: boolean;
    sufficient: boolean;
    description: string;
}
