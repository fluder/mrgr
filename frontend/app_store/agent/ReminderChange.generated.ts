// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.reminders.ReminderChange

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface ReminderChangeData {
    action: string;
    by: string;
    type: string;
    text: string;
    event: string;
    version: number;
    id: string;
    schedule: string;
    on: boolean;
    next_at: string;
}
