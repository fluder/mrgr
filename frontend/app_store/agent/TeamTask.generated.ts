// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.tasks.TeamTask
import { TaskEntryData } from "./TaskEntry.generated";
import { AttachmentData } from "./Attachment.generated";
import { DescriptionVersionData } from "./DescriptionVersion.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface TeamTaskData {
    id: string;
    n: number;
    title: string;
    ref: string;
    parent: string | null;
    owner: string;
    assignee: string | null;
    holder: string | null;
    watchers: string[];
    worktree: string | null;
    delivered: boolean;
    closed: boolean;
    created_at: string;
    history: TaskEntryData[];
    description: string;
    attachments: AttachmentData[];
    note: string;
    note_at: string;
    note_by: string;
    paused: string;
    paused_at: string;
    paused_by: string;
    unread_comments: number;
    collapsed: boolean;
    tags: string[];
    history_count: number;
    history_event_count: number;
    last_activity_at: string;
    description_comment: TaskEntryData | null;
    description_versions: DescriptionVersionData[];
    description_edited: boolean;
    texts_left_out: string[];
    texts_rev: string;
    description_version_count: number;
    description_version_at: string;
    description_version_by: string;
}
