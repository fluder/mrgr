// A question of a member to the user: a message of the member with `question`, its answer a message of the user with
// `answer_to`. The open ones are `questions` of the member (message ids, in the order to show them).
import { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import { QuestionData } from "@/app_store/agent/Question.generated";

export type QuestionMessage = TeamMessageData & { question: QuestionData };

// What send_message returns; a click may find the question closed or changed, then nothing was sent.
export type SendResult = "sent" | "closed" | "changed";

// Rows loaded by scrolling up are copies that do not update: the team's own message wins when it has one.
export const liveMessage = (team: ProjectTeamStore, message: TeamMessageData): TeamMessageData =>
    team.messages.find(m => m.id === message.id) ?? message;

// The first answer is the advised one when the question comes with advice.
export const advisedAnswer = (question: QuestionData): number => question.advice ? 0 : -1;
