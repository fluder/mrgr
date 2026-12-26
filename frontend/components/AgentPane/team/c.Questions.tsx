// The questions of a member chat, bound to the page's stores.
import React from "react";
import { observer } from "mobx-react-lite";
import { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import { AgentPaneStore } from "../store";
import { QuestionBlock, WaitingQuestions } from "../questions";
import { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import { liveMessage } from "../questions/model";

export interface QuestionActions {
    disabled: boolean;
    onAnswer: (message: TeamMessageData, answer: string) => void;
    onReply: (message: TeamMessageData) => void;
}

// A question at its place in the chat.
export const ChatQuestion = observer(function ChatQuestion(props: {
    store: AgentPaneStore; member: ProjectMemberStore; message: TeamMessageData; actions: QuestionActions;
}) {
    const { store, member, actions } = props;
    const message = liveMessage(store.team!, props.message);
    return <QuestionBlock text={message.text} disabled={actions.disabled}
                          question={store.questions.isOpen(member, message) ? message.question : null}
                          onAnswer={answer => actions.onAnswer(message, answer)} onReply={() => actions.onReply(message)} />;
});

export const MemberWaiting = observer(function MemberWaiting(props: {
    store: AgentPaneStore; member: ProjectMemberStore; actions: QuestionActions;
}) {
    const { store, member, actions } = props;
    const id = member.member_id;
    const open = store.questions.openQuestions(store.team!, member);
    const isOpen = store.questions.isListOpen(id);
    return (
        <WaitingQuestions count={open.length} isOpen={isOpen} toggle={() => store.questions.toggleList(id)}>
            {isOpen && open.map(message =>
                <ChatQuestion key={message.id} store={store} member={member} message={message} actions={actions} />)}
        </WaitingQuestions>
    );
});
