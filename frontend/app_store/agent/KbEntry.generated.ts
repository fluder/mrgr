// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.knowledge.KbEntry

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface KbEntryData {
    id: string;
    member: string;
    space: string;
    kind: string;
    text: string;
    why: string;
    source: string;
    source_message: string | null;
    created_at: string;
    updated_at: string;
    pinned: boolean;
    tags: string[];
}
