// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.code_search.CodeDiagnostic

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface CodeDiagnosticData {
    line: number;
    column: number;
    end_line: number;
    end_column: number;
    severity: number;
    code: number;
    message: string;
    source: string;
}
