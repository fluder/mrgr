import { makeObservable, observable, reaction, runInAction } from "mobx";
import type { ListMemo } from "@/components/toolkit/VirtualList";
import { ChatSearchStore } from "./search/store";

// A row of a chat as the joining needs it: `n` only grows along a chat and never changes (null: a row that has none).
export type HistoryRow = { n: number | null };
export type HistoryWindow<T> = { items: T[]; more: boolean };  // what older_items answers

export const WINDOW_ROWS = 150;
const MAX_HELD_ROWS = 300;  // older rows a chat at its end keeps beyond those that fill its view
export const MAX_REACH_ROWS = 20 * WINDOW_ROWS;  // how far back `reach` reads

export type FindAnswer = { hits: number[]; more: boolean } | null;  // what find_text answers; null: a newer search ended it
// The calls of one chat: a member's (ProjectTeam) or an agent session's.
export type HistorySource<T> = {
    older: (before: number, limit: number) => Promise<HistoryWindow<T>>;
    newer: (after: number, limit: number) => Promise<HistoryWindow<T>>;
    find: (text: string) => Promise<FindAnswer>;
};

export type Reached = "there" | "gone" | "too_far" | "failed";

const smallest = (rows: HistoryRow[]) => rows.reduce<number | null>((min, r) => r.n !== null && (min === null || r.n < min) ? r.n : min, null);
const largest = (rows: HistoryRow[]) => rows.reduce<number | null>((max, r) => r.n !== null && (max === null || r.n > max) ? r.n : max, null);

// The rows of one chat that are not in its live part: the windows read back from the server and the rows the live part
// has dropped from its front. `rows` is both together. Held by the owner of the chat, so they outlive its list.
export class ChatHistory<T extends HistoryRow> {
    loading = false;
    readonly search: ChatSearchStore;
    epoch = 0;  // another value: the chat's list shows other rows than before and starts anew
    loadingWindow = false;
    follows: () => boolean = () => true;  // the chat's list is at its end
    shown: () => boolean = () => false;  // the chat's list is on screen

    private version = 0;  // bumped when `older` changes apart from a change of the live part
    private older: T[] = [];
    private more = true;
    private room = false;
    private failed: { gesture?: number } | null = null;  // the last request for older rows, made in that gesture
    private needed = 0;  // older rows it took to fill the view of a list at its end: those are never let go
    private generation = 0;  // an answer to a request made before a reset is dropped
    private seen: T[] = [];  // the live rows as last looked at
    private gapAfter: number | null = null;  // rows are missing above this number, in front of the live part
    private gaps = 0;
    private hold = false;  // the gap opened at the end of a list on screen: the rows behind it wait until it is closed
    private filling = false;
    private reaching = false;  // reading back to one row: the chat does not count as at its end, so nothing is let go
    private request: Promise<void> = Promise.resolve();  // the last request for older rows
    private stop: () => void;
    // The rows around a search hit far back, shown instead of the chat's own until they reach its newest row or are left.
    // The chat's own rows (`older` and the live ones) go on being kept meanwhile.
    private win: T[] | null = null;
    private winMore = false;  // rows in front of the window may be read
    private winGeneration = 0;
    private winFailed: { gesture?: number } | null = null;
    private start: ListMemo | null = null;  // where the next fresh list begins
    private wiped = false;  // the chat lost all its rows (a session reset): the search and the window go too

    // `live` is undefined while the chat's entity is not there.
    constructor(private live: () => T[] | undefined, readonly source: HistorySource<T>, private key: (row: T) => string) {
        makeObservable<ChatHistory<T>, "version">(this, { loading: observable, loadingWindow: observable, epoch: observable, version: observable });
        this.search = new ChatSearchStore(this);
        // Also while no list shows the chat: a row dropped then must not leave a gap.
        this.stop = reaction(() => this.live()?.slice(), () => {
            this.capture();
            this.release();
            this.fill();
            if (this.wiped) this.endSearch();  // not in `capture`: that also runs in a render
        });
        this.capture();
    }

    // Older rows and live ones as one list. Looks at the live part first, so that a render which hears of a dropped row
    // before the reaction above does has it too.
    get rows(): T[] {
        this.version;  // observed
        const live = this.capture();
        this.release();
        if (this.win) {
            const now = new Map(live.map(row => [row.n, row]));  // a row still changing does so in the live list only
            return this.win.map(row => now.get(row.n) ?? row);
        }
        const after = this.gapAfter;
        if (this.hold && after !== null) return this.older.filter(row => row.n === null || row.n <= after);  // as on screen
        return this.older.length ? this.older.concat(live) : live;
    }

    // Room above the first row for the spinner: once a window has said that there are earlier rows. It comes and goes only
    // in an update that puts rows in front, so that no row moves (an answer without rows leaves it as it is).
    get hasRoom(): boolean {
        const rows = this.rows;
        return (this.win ? this.winMore : this.room) && smallest(rows) !== 0;  // 0 is the first row of the chat
    }

    // Rows in front of the first one may still be read.
    get mayHaveEarlier(): boolean {
        const rows = this.rows;
        return (this.win ? this.winMore : this.more) && smallest(rows) !== 0;
    }

    isOlder(key: string): boolean {
        if (this.win) return !this.seen.some(row => this.key(row) === key);
        return this.older.some(row => this.key(row) === key);
    }

    olderKeys(): string[] {
        return this.older.concat(this.win ?? []).map(this.key);
    }

    // The list shows a window that ends before the newest row of the chat.
    get endOpen(): boolean {
        this.version;  // observed
        return this.win !== null;
    }

    get busy(): boolean {
        return this.endOpen ? this.loadingWindow : this.loading;
    }

    keyOfRow(row: T): string {
        return this.key(row);
    }

    keyOf(n: number): string | null {
        const row = this.rows.find(r => r.n === n);
        return row ? this.key(row) : null;
    }

    takeStart(): ListMemo | null {
        const start = this.start;
        this.start = null;
        return start;
    }

    // Brings the row numbered `n` into the rows, however far back it is; false: not there (any more), or cancelled.
    // Until the rows around it are here nothing changes.
    async openAt(n: number, cancelled: () => boolean): Promise<boolean> {
        if (this.keyOf(n) !== null) return true;
        if (this.win && this.older.concat(this.seen).some(row => row.n === n)) {
            this.leaveWindow(n);
            return true;
        }
        const [before, after] = await Promise.all([this.source.older(n + 1, WINDOW_ROWS), this.source.newer(n, WINDOW_ROWS)]);
        if (cancelled()) return false;
        const at = before.items.find(row => row.n === n);
        if (!at) return false;
        runInAction(() => {
            this.win = before.items.concat(after.items);
            this.winMore = before.more;
            this.winGeneration++;
            this.winFailed = null;
            this.loadingWindow = false;
            if (!after.more) this.join();
            this.startAt(this.key(at));
        });
        return true;
    }

    // Back to the chat's own rows: at their end, or at the row numbered `n`.
    leaveWindow(n?: number) {
        if (!this.win) return;
        runInAction(() => {
            this.win = null;
            this.winGeneration++;
            this.loadingWindow = false;
            const row = n === undefined ? undefined : this.older.concat(this.seen).find(r => r.n === n);
            this.startAt(row ? this.key(row) : null);
        });
    }

    private endSearch() {
        this.wiped = false;
        runInAction(() => {
            this.search.close();
            this.leaveWindow();
        });
    }

    // The window's next rows towards the newest one.
    loadNewer(gesture: number) {
        this.loadWindow(false, gesture);
    }

    private startAt(key: string | null) {
        // Said before the fresh list is there: the rows asked for in its first render must not be let go.
        if (key !== null) this.follows = () => false;
        this.start = key === null ? { stuck: true, anchor: null } : { stuck: false, anchor: { key, inset: 0 } };
        this.epoch++;
        this.version++;
    }

    private loadWindow(front: boolean, gesture?: number) {
        const win = this.win;
        if (!win || this.loadingWindow || (front && !this.winMore)) return;
        if (this.winFailed && (gesture === undefined || gesture === this.winFailed.gesture)) return;
        const edge = front ? smallest(win) : largest(win);
        if (edge === null) return;
        const generation = this.winGeneration;
        runInAction(() => { this.loadingWindow = true; });
        (front ? this.source.older(edge, WINDOW_ROWS) : this.source.newer(edge, WINDOW_ROWS)).then(
            answer => runInAction(() => {
                if (generation !== this.winGeneration || !this.win) return;
                this.loadingWindow = false;
                this.winFailed = null;
                const have = new Set(this.win.map(row => row.n));
                const fresh = answer.items.filter(row => !have.has(row.n));
                this.win = front ? fresh.concat(this.win) : this.win.concat(fresh);
                if (front) this.winMore = answer.more;
                else if (!answer.more) this.join();
                this.version++;
            }),
            () => runInAction(() => {
                if (generation !== this.winGeneration) return;
                this.loadingWindow = false;
                this.winFailed = { gesture };
            }),
        );
    }

    // The window reaches the newest row: it and the chat's own rows become one chat again. Only rows at the end come.
    private join() {
        const live = this.capture();
        const win = this.win;
        if (!win || this.gapAfter !== null) return;  // rows are missing in the chat's own: asked again later
        const first = smallest(live), last = largest(win);
        const liveKeys = new Set(live.map(this.key));
        this.older = win.concat(this.older.filter(row => row.n !== null && last !== null && row.n > last))
            .filter(row => !liveKeys.has(this.key(row)) && (first === null || row.n === null || row.n < first));
        this.more = this.room = this.winMore;
        this.failed = null;
        this.needed = 0;
        this.generation++;
        this.win = null;
        this.winGeneration++;
    }

    // The list came to its end: let a long past go.
    viewChanged() {
        if (this.releasable()) runInAction(() => { this.version++; });
    }

    // The next window. One request at a time; its rows and the end of `loading` arrive in one update. After a failed one,
    // only the user asks again, once per gesture (no gesture: the chat was shown).
    load(byUser: boolean, gesture?: number) {
        if (this.win) {
            this.loadWindow(true, byUser ? gesture : undefined);
            return;
        }
        if (this.loading || !this.more) return;
        if (this.failed && (!byUser || (gesture !== undefined && gesture === this.failed.gesture))) return;
        const before = smallest(this.rows) ?? Number.MAX_SAFE_INTEGER;
        if (before <= 0) return;
        const generation = this.generation;
        const forRoom = this.atEnd();  // a list at its end asks only while its rows do not fill the view
        runInAction(() => { this.loading = true; });
        this.request = this.source.older(before, WINDOW_ROWS).then(
            answer => runInAction(() => {
                this.loading = false;
                const have = new Set(this.older.concat(this.capture()).map(row => row.n));  // looks at the live part: that may reset
                if (generation !== this.generation) return;
                const fresh = answer.items.filter(row => !have.has(row.n));
                this.older = fresh.concat(this.older);
                this.more = answer.more;
                this.failed = null;
                if (forRoom) this.needed = this.older.length;
                if (fresh.length) this.room = answer.more;
                this.version++;
            }),
            () => runInAction(() => {
                this.loading = false;
                this.failed = { gesture };
            }),
        );
    }

    // Reads window after window until the row numbered `n` is there. The rows are held until `arrived`, which the
    // caller owes after "there" (once it has moved its list to the row) and to give up; after `cancelled` it reads no more.
    // `context`: that many rows in front of it are read too, as far as the chat has them and they can be read.
    async reach(n: number, cancelled: () => boolean, context = 0): Promise<Reached> {
        this.leaveWindow();
        this.reaching = true;
        while (!cancelled()) {
            const rows = this.rows;
            const at = rows.findIndex(row => row.n === n), there = at >= 0;
            if (at >= context) return "there";
            const oldest = smallest(rows);
            if (this.gapAfter !== null) return there ? "there" : "failed";  // rows are missing in the middle: nothing can be told yet
            if (!there && oldest !== null && oldest < n) return "gone";
            if (!this.more) return there ? "there" : "gone";
            if (rows.length >= MAX_REACH_ROWS) return there ? "there" : "too_far";
            const waited = this.loading;
            if (!waited) {
                this.failed = null;  // a press is a new ask
                this.load(true);
            }
            await this.request;
            if (!waited && (this.failed || (this.more && smallest(this.rows) === oldest))) return there ? "there" : "failed";
        }
        return "failed";  // cancelled: nobody reads this
    }

    arrived() {
        this.reaching = false;
    }

    private atEnd(): boolean {
        return !this.win && !this.reaching && this.follows();
    }

    dispose() {
        this.stop();
        this.search.close();
        this.generation++;
        this.winGeneration++;
        this.gapAfter = null;
    }

    private reset() {
        this.older = [];
        this.more = true;
        this.failed = null;
        this.needed = 0;
        this.gapAfter = null;
        this.generation++;
    }

    private releasable(): boolean {
        return this.older.length > this.needed + MAX_HELD_ROWS && this.gapAfter === null && this.atEnd();
    }

    private release() {
        if (!this.releasable()) return;
        this.older = this.older.slice(this.older.length - this.needed);
        this.more = true;
        this.failed = null;
        this.generation++;
    }

    // Keeps the rows the live part dropped from its front. Looking twice at the same rows changes nothing.
    private capture(): T[] {
        const live = this.live()?.slice();
        if (!live) return this.seen;
        const before = this.seen;
        this.seen = live;
        const first = smallest(live);
        if (!live.length) {
            if (before.length) {
                this.reset();
                this.room = false;
                this.wiped = true;
            }
        } else if (first !== null) {
            const still = new Set(live.map(this.key));
            if (before.some(row => row.n !== null)) {
                const kept = before.findIndex(row => row.n !== null && row.n >= first);
                const dropped = (kept < 0 ? before : before.slice(0, kept)).filter(row => !still.has(this.key(row)));
                if (kept >= 0) {
                    if (dropped.length) this.older = this.older.concat(dropped);
                } else if (this.follows() && !this.shown()) {  // nothing in common, and nothing on screen to keep
                    this.reset();
                } else {  // rows may be missing between the two: the rows stay, `fill` reads what is missing
                    if (this.gapAfter === null) this.hold = this.follows();
                    this.older = this.older.concat(dropped);
                    this.gapAfter ??= largest(this.older);
                    this.gaps++;
                }
            }
            // The live part may also reach further back than it did: those rows are its own again.
            if (this.older.some(row => still.has(this.key(row)) || (row.n !== null && row.n >= first))) {
                this.older = this.older.filter(row => !still.has(this.key(row)) && (row.n === null || row.n < first));
            }
        }
        return live;
    }

    // Closes the gap left when the whole live part was replaced: one window in front of the live rows, in one update
    // with them. If it does not reach down to the kept rows, those are let go: at the end the window takes their place
    // at once. If it cannot be read, only the live rows are left.
    private fill() {
        const after = this.gapAfter, before = smallest(this.seen);
        if (after === null || before === null || this.filling) return;
        const generation = this.generation, gaps = this.gaps;
        this.filling = true;
        const settle = (apply: () => void, refused = false) => runInAction(() => {
            this.filling = false;
            this.capture();
            // An answer for another gap asks again. A refusal does not keep rows hidden for that.
            if ((generation !== this.generation || gaps !== this.gaps) && !(refused && this.hold && this.gapAfter !== null)) {
                this.fill();
                return;
            }
            apply();
            this.version++;
        });
        this.source.older(before, WINDOW_ROWS).then(
            answer => settle(() => {
                const reaches = !answer.more || answer.items.some(row => row.n !== null && row.n <= after);
                if (!reaches) {
                    const atEnd = this.follows();
                    // Dropped by the live part since the request: not in the answer.
                    const late = this.older.filter(row => row.n !== null && row.n >= before);
                    this.reset();
                    if (!atEnd) return;
                    const have = new Set(this.seen.map(row => row.n));
                    this.older = answer.items.concat(late).filter(row => !have.has(row.n));
                    this.more = this.room = answer.more;
                    return;
                }
                const have = new Set(this.older.concat(this.seen).map(row => row.n));
                const missing = answer.items.filter(row => row.n !== null && row.n > after && !have.has(row.n));
                const merged: T[] = [];  // by number: a second gap has its rows further down
                let next = 0;
                for (const row of this.older) {
                    while (row.n !== null && next < missing.length && missing[next].n! < row.n) merged.push(missing[next++]);
                    merged.push(row);
                }
                this.older = merged.concat(missing.slice(next));
                this.gapAfter = null;
            }),
            () => settle(() => {
                this.reset();
            }, true),
        );
    }
}
