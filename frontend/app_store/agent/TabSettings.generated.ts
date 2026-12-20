// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.agent.agent_session.TabSettings

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface TabSettingsData {
    model: string | null;
    effort: string | null;
    backend: string | null;
    readonly_mode: boolean | null;
    draft_prompt: string | null;
    position: number | null;
}
