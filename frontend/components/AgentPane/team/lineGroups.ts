import { observable, runInAction } from "mobx";
import { MAX_HELD_ROWS, useHeldFront } from "@/components/toolkit/VirtualList";

// Knowledge / reminder lines directly after each other form a group: the first line shows, the rest are folded
// behind "N more". Folded lines stay rows of the list (they render nothing), so row keys and counts do not change
// when a group folds or opens. Opened groups are kept here by the ids of their lines: they survive row unmounts
// and tab switches, and a group stays open when lines join it or its oldest ones leave the history.
const opened = observable.set<string>();

export type LineGroup = {
    head: boolean;    // the group's first line: it carries the "N more" row
    more: number;     // lines after the first
    open: boolean;
    toggle: () => void;
};

// A line that shows nothing: not the first of a folded group.
export const isFolded = (group: LineGroup | undefined) => !!group && !group.head && !group.open;

// The group of each line that is in one (two or more lines), by message id. `scope` keeps members apart.
export function useLineGroups<T extends { id: string }>(scope: string, messages: T[], isLine: (m: T) => boolean): Map<string, LineGroup> {
    // The rows as VirtualList shows them, the ones it still holds after the server dropped them included.
    const rows = useHeldFront(new Map([[scope, { items: messages, hold: true }]]), m => m.id, MAX_HELD_ROWS).get(scope)!;
    const groups = new Map<string, LineGroup>();
    let run: string[] = [];
    const close = () => {
        if (run.length > 1) {
            const keys = run.map(id => `${scope}:${id}`);
            const open = keys.some(k => opened.has(k));
            const toggle = () => runInAction(() => keys.forEach(k => { if (open) opened.delete(k); else opened.add(k); }));
            run.forEach((id, i) => groups.set(id, { head: i === 0, more: keys.length - 1, open, toggle }));
        }
        run = [];
    };
    rows.forEach(m => { if (isLine(m)) run.push(m.id); else close(); });
    close();
    return groups;
}
