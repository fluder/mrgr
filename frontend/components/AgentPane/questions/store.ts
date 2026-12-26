import { makeAutoObservable, observable, runInAction } from "mobx";
import { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import { QuestionMessage, SendResult, liveMessage } from "./model";

export interface Reply {
    id: string;    // the question's message id
    text: string;  // as it was when Reply was pressed: the bar shows it and it is sent along, whatever changes since
}

const REPLIES_KEY = "waiting-replies";

// Pending replies are kept in the browser: after a reload the next message typed to the member still answers its
// question. Keyed by team and member.
function storedReplies(): Record<string, Reply> {
    try { return JSON.parse(localStorage.getItem(REPLIES_KEY) ?? "{}"); } catch { return {}; }
}

function storeReply(key: string, reply: Reply | null) {
    const all = storedReplies();
    if (reply) all[key] = { id: reply.id, text: reply.text };
    else delete all[key];
    try { localStorage.setItem(REPLIES_KEY, JSON.stringify(all)); } catch { /* storage unavailable */ }
}

// The questions of the member chats as this page sees them: the list's open state, the question a typed reply goes to,
// and the clicks on the way.
export class QuestionsStore {
    private listMember: string | null = null;
    private replies = observable.map<string, Reply>(Object.entries(storedReplies()));  // by "<team id>:<member id>"
    private clicked = observable.set<string>();         // "<message id>:<version>"

    constructor() {
        makeAutoObservable(this);
    }

    isListOpen(memberId: string): boolean {
        return this.listMember === memberId;
    }

    toggleList(memberId: string) {
        this.listMember = this.listMember === memberId ? null : memberId;
    }

    closeList() {
        this.listMember = null;
    }

    replyOf(team: ProjectTeamStore, memberId: string): Reply | null {
        return this.replies.get(`${team.team_id}:${memberId}`) ?? null;
    }

    reply(team: ProjectTeamStore, memberId: string, message: Reply) {
        this.setReply(`${team.team_id}:${memberId}`, { id: message.id, text: message.text });
        this.closeList();
    }

    cancelReply(team: ProjectTeamStore, memberId: string) {
        this.setReply(`${team.team_id}:${memberId}`, null);
    }

    private setReply(key: string, reply: Reply | null) {
        if (reply) this.replies.set(key, reply);
        else this.replies.delete(key);
        storeReply(key, reply);
    }

    // Open on the server and not just answered here. A copy of an old row saying open without being listed is closed.
    isOpen(member: ProjectMemberStore, message: TeamMessageData): message is QuestionMessage {
        const question = message.question;
        return question?.state === "open" && !this.clicked.has(`${message.id}:${question.version}`)
            && member.questions.includes(message.id);
    }

    openQuestions(team: ProjectTeamStore, member: ProjectMemberStore): QuestionMessage[] {
        // From the team's messages, not the chat rows: a question can be far above what the chat has loaded.
        return member.questions
            .map(id => team.messages.find(m => m.id === id))
            .filter((m): m is QuestionMessage => !!m && this.isOpen(member, m));
    }

    // An answer button. The question shows as answered at once and opens again if nothing was sent.
    async click(team: ProjectTeamStore, member: ProjectMemberStore, message: TeamMessageData, answer: string) {
        if (!message.question || !this.isOpen(member, liveMessage(team, message))) return;
        const version = message.question.version;  // the one on screen, whose answers were offered
        const key = `${message.id}:${version}`;
        this.clicked.add(key);
        try {
            // Only the answer's text: attachments and context waiting in the input stay there.
            const result: SendResult = await team.send_message(member.member_id, answer, undefined, null, null, message.id, version);
            if (result !== "sent") runInAction(() => { this.clicked.delete(key); });  // the live state is right
        } catch (e) {
            runInAction(() => { this.clicked.delete(key); });
            throw e;
        }
    }
}
