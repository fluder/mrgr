// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.agent.agent_session.WaitingMessage
import { AttachmentData } from "./Attachment.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface WaitingMessageData {
    id: string;
    text: string;
    attachments: AttachmentData[];
    at: string;
}
