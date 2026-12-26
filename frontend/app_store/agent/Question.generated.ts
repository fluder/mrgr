// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.questions.Question

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface QuestionData {
    advice: string;
    answers: string[];
    stops_work: boolean;
    state: string;
    version: number;
}
