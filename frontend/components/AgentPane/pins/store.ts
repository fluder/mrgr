import { makeAutoObservable, observable, runInAction } from "mobx";
import { t } from "@/i18n";
import { ChatHistory, MAX_REACH_ROWS } from "../history";

// A press on the bar, until the chat has acted on it: an object per press.
export interface PinJump {
    memberId: string;
    id: string;
    n: number;
}

// The pins of the member chats as this page sees them: where each bar stands, the press on its way and the message
// marked as reached. The pins themselves are the server's.
export class PinsStore {
    jump: PinJump | null = null;
    marked: string | null = null;  // message id
    seeking: PinJump | null = null;  // the press whose message is being read from the history
    private history: ChatHistory<any> | null = null;  // that history
    private from = observable.map<string, number>();  // by member id: the number of the pin the bar was left at
    private errors = observable.map<string, string>();

    constructor() {
        makeAutoObservable<PinsStore, "history">(this, { jump: observable.ref, seeking: observable.ref, history: false });
    }

    shownFrom(memberId: string): number | null {
        return this.from.get(memberId) ?? null;
    }

    // `older`: the pin the bar moves on to, null back to the newest.
    press(memberId: string, id: string, n: number, older: number | null) {
        if (this.seeking) return;  // one read at a time
        this.errors.delete(memberId);
        this.jump = { memberId, id, n };
        if (older === null) this.from.delete(memberId);
        else this.from.set(memberId, older);
    }

    // The message of the press is not loaded: read back to it. When it is there the chat finds it and jumps.
    async seek(history: ChatHistory<any>) {
        const jump = this.jump;
        if (!jump || this.seeking === jump) return;
        this.seeking = jump;
        this.history = history;
        const reached = await history.reach(jump.n, () => this.seeking !== jump);
        if (this.seeking !== jump || reached === "there") return;
        runInAction(() => {
            this.jumped();
            this.errors.set(jump.memberId,
                reached === "gone" ? t("team_pin_gone")
                    : reached === "too_far" ? t("team_pin_too_far").replace("{n}", String(MAX_REACH_ROWS))
                    : t("team_pin_load_failed"));
        });
    }

    // The press is done with: reached, given up, or cancelled (the chat was left, a message was sent).
    jumped() {
        this.history?.arrived();
        this.history = null;
        this.seeking = null;
        this.jump = null;
    }

    mark(id: string | null) {
        this.marked = id;
    }

    errorOf(memberId: string): string | null {
        return this.errors.get(memberId) ?? null;
    }

    // One pin or unpin call. A new pin is the newest one the user asked for: the bar goes back to the newest.
    async change(memberId: string, pinning: boolean, call: () => Promise<unknown>) {
        this.errors.delete(memberId);
        if (pinning) this.from.delete(memberId);
        try {
            await call();
        } catch (e: any) {
            runInAction(() => { this.errors.set(memberId, e?.message ?? String(e)); });
        }
    }

    refuse(memberId: string, message: string) {
        this.errors.set(memberId, message);
    }
}
