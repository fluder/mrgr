// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.reminders.Reminder

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface ReminderData {
    member: string;
    event: string;
    text: string;
    version: number;
    updated_by: string;
    updated_at: string;
}
