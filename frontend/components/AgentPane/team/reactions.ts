import type React from "react";
import { makeAutoObservable } from "mobx";
import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";
import type { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";

// The emojis the picker offers (content, not icons).
export const REACTION_EMOJIS = ["👍", "✅", "👀", "❤️", "🚀", "❌"];

// The `by` the backend stores for a reaction of the signed-in user (members use their member id).
export const REACTION_USER = "user";

export type ReactionGroup = { emoji: string; count: number; own: boolean; by: string[] };

// One emoji per group, in the order of the first reaction.
export function groupReactions(m: TeamMessageData): ReactionGroup[] {
    const groups = new Map<string, ReactionGroup>();
    for (const r of m.reactions ?? []) {
        const g = groups.get(r.emoji) ?? { emoji: r.emoji, count: 0, own: false, by: [] };
        g.count += 1;
        g.own = g.own || r.by === REACTION_USER;
        g.by.push(r.by);
        groups.set(r.emoji, g);
    }
    return [...groups.values()];
}

// An entry of the picker under the emojis.
export type MenuAction = { title: string; content: React.ReactNode; run: () => void };

// The picker popup and the toggle call of one chat. `react` is ProjectTeam.react (a toggle on the server).
export class ReactionsStore {
    menu = new ContextMenuStore();
    error: string | null = null;

    constructor(private react: (msgId: string, emoji: string) => Promise<any>) {
        makeAutoObservable<ReactionsStore, "react">(this, { menu: false, react: false });
    }

    toggle(msgId: string, emoji: string) {
        this.error = null;
        this.react(msgId, emoji).catch((e: any) => { this.setError(e?.message ?? String(e)); });
    }

    setError(text: string | null) {
        this.error = text;
    }

    // The emoji row is one option of the menu (picking closes it and toggles), `action` another under it; a message that
    // takes no reactions has no row.
    openPicker(x: number, y: number, msgId: string, row: ((pick: (emoji: string) => void) => React.ReactNode) | null, action: MenuAction | null) {
        const pick = (emoji: string) => { this.menu.close(); this.toggle(msgId, emoji); };
        const options = [
            ...(row ? [{ title: "", value: "emoji", content: row(pick) }] : []),
            ...(action ? [{ title: action.title, value: "action", content: action.content }] : []),
        ];
        this.menu.show(x, y, options, value => { if (value === "action") action?.run(); }, msgId);
    }
}
