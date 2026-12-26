// GENERATED FILE -- do not edit by hand.
// Regenerate with `npm run codegen:stores` (see frontend/package.json).
// Source: agent.app.team.project_team.TeamMessage
import { AttachmentData } from "./Attachment.generated";
import { ContextRefData } from "./ContextRef.generated";
import { ReactionData } from "./Reaction.generated";
import { KbChangeData } from "./KbChange.generated";
import { ReminderChangeData } from "./ReminderChange.generated";
import { QuestionData } from "./Question.generated";
import { AnswerToData } from "./AnswerTo.generated";

// Plain nested model, not @observable -- never stamped with _entity_class_name
// at runtime, so wrapEntity() can't turn this into a Store. Data shape only.
export interface TeamMessageData {
    id: string;
    sender: string;
    recipient: string;
    party_name: string;
    text: string;
    at: string;
    state: string;
    read: boolean;
    about: string[];
    kind: string;
    task: string | null;
    event: string | null;
    urgent: boolean;
    attachments: AttachmentData[];
    context_files: string[];
    context_refs: ContextRefData[];
    reactions: ReactionData[];
    kb: KbChangeData | null;
    reminder: ReminderChangeData | null;
    question: QuestionData | null;
    answer_to: AnswerToData | null;
    n: number;
}
