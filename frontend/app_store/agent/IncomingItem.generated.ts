// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.shared.types.prompt_event.IncomingItem

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface IncomingItemData {
    kind: string;
    sender: string;
    at: string;
    text: string;
    task: string;
    event: string;
}
