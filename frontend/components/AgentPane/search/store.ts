import { makeAutoObservable } from "mobx";
import { isUnknownAgentCall } from "@/app_store/rpc_error";
import type { ChatHistory } from "../history";

export type SearchState = "idle" | "searching" | "loading" | "done" | "failed" | "old_agent";
// The row of the hit gone to; `serial` grows with every step, also onto the same row.
export type SearchHit = { key: string; serial: number; query: string };

const isOldAgent = (error: unknown) => ["find_text", "newer_items", "older_items"].some(method => isUnknownAgentCall(error, method));

// The search of one chat: the text, the rows that hold it (newest first) and the one gone to.
export class ChatSearchStore {
    open = false;
    text = "";
    state: SearchState = "idle";
    hits: number[] = [];
    more = false;  // there are more than `hits`
    index = 0;
    hit: SearchHit | null = null;
    focusRequest = 0;  // grows when the field is asked for: it takes the focus
    private asked = 0;  // an answer to an earlier question is dropped
    private serial = 0;

    constructor(private history: ChatHistory<any>) {
        makeAutoObservable<ChatSearchStore, "history" | "asked" | "serial">(this, { history: false, asked: false, serial: false });
    }

    // Opens the search, or brings the focus back to it.
    show() {
        this.open = true;
        this.focusRequest++;
    }

    close() {
        if (!this.open) return;
        this.setText("");  // ends a running search
        this.open = false;
    }

    setText(text: string) {
        if (text === this.text) return;
        this.text = text;
        const asked = ++this.asked;
        this.hits = [];
        this.more = false;
        this.index = 0;
        this.hit = null;
        if (!text.trim()) {
            this.state = "idle";
            this.history.source.find("").catch(() => {});
            return;
        }
        this.state = "searching";
        this.history.source.find(text).then(
            answer => this.found(asked, answer),
            error => this.fail(asked, error),
        );
    }

    older() { this.step(1); }

    newer() { this.step(-1); }

    private step(by: number) {
        const count = this.hits.length;
        if (!count) return;
        this.index = (this.index + by + count) % count;
        this.go();
    }

    private found(asked: number, answer: { hits: number[]; more: boolean } | null) {
        if (asked !== this.asked || !answer) return;
        this.hits = answer.hits;
        this.more = answer.more;
        if (this.hits.length) this.go();
        else this.state = "done";
    }

    private go() {
        const asked = ++this.asked, n = this.hits[this.index], query = this.text;
        this.state = this.history.keyOf(n) === null ? "loading" : "done";
        this.history.openAt(n, () => asked !== this.asked).then(
            there => this.arrived(asked, there ? this.history.keyOf(n) : null, query),
            error => this.fail(asked, error),
        );
    }

    private arrived(asked: number, key: string | null, query: string) {
        if (asked !== this.asked) return;
        this.state = key === null ? "failed" : "done";
        if (key !== null) this.hit = { key, query, serial: ++this.serial };
    }

    private fail(asked: number, error: unknown) {
        if (asked !== this.asked) return;
        if (!isOldAgent(error)) console.error("chat search", error);
        this.state = isOldAgent(error) ? "old_agent" : "failed";
    }
}
