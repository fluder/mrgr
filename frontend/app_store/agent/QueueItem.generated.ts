// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.doers.QueueItem
import { AttachmentData } from "./Attachment.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface QueueItemData {
    id: string;
    member: string;
    task: string;
    instruction: string;
    state: string;
    added_at: string;
    added_by: string;
    started_at: string;
    finished_at: string;
    session_id: string;
    fresh: boolean;
    result: string;
    priority: number;
    jump: boolean;
    interrupted_at: string;
    breaks: number;
    hold_reason: string;
    blocked: boolean;
    question: string;
    answer: string;
    resume_blocked: boolean;
    history: Record<string, unknown>[];
    kb: string[];
    files: AttachmentData[];
}
