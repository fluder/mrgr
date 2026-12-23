import React from "react";

// virtua's `shift` for the render in which rows were removed from the front of a list that sits at its history
// cap (the server drops the oldest in chunks, so that is a real count change): virtua then keeps the scroll
// position by removing the sizes of the dropped rows. Takes the row keys of one or more lists by id and returns the
// ids to pass `shift` for; `onTrim` gets the id and the number of dropped rows, so a saved index position can
// follow. Not set for appends or other changes.
export function useShiftOnTrim(lists: Map<string, string[]>, onTrim?: (id: string, removed: number, removedKeys: string[]) => void): Set<string> & { held: Map<string, number> } {
    const prev = React.useRef(new Map<string, string[]>());
    const [, again] = React.useState(0);
    const trimmed = new Map<string, number>();
    const dropped = new Map<string, string[]>();
    const held = new Map<string, number>();
    lists.forEach((keys, id) => {
        const before = prev.current.get(id);
        const removed = before && keys.length > 0 && keys.length < before.length ? before.indexOf(keys[0]) : -1;
        if (removed > 0) {
            trimmed.set(id, removed);
            dropped.set(id, before!.slice(0, removed));
            // virtua's shift removes (old length - new length) rows from the front: that is only the dropped count when no
            // row was appended in the same render. The appended rows are held back for this render (`held`) and shown by a second one.
            const appended = keys.length - (before!.length - removed);
            if (appended > 0) held.set(id, appended);
        }
    });
    React.useLayoutEffect(() => {
        prev.current = lists;
        trimmed.forEach((removed, id) => onTrim?.(id, removed, dropped.get(id) ?? []));
        if (held.size) again(n => n + 1);
    });
    return Object.assign(new Set(trimmed.keys()), { held });
}

// The rows a list shows while the reader is scrolled up. A capped history keeps only the newest rows and drops the
// oldest as new ones arrive, so a row being read would leave the list within seconds (and the view with it). While
// `hold` is set for a list, the rows dropped from its front are kept here and shown in front of the owner's rows;
// when the reader is back at the bottom they are released in one step (a real count change, so virtua's `shift` applies
// there, see useShiftOnTrim). Returns the rows to show by list id.
export function useHeldFront<T>(lists: Map<string, { items: T[]; hold: boolean }>, keyOf: (item: T) => string, maxKept = Infinity): Map<string, T[]> {
    const state = React.useRef(new Map<string, { prev: T[]; kept: T[] }>());
    const shown = new Map<string, T[]>(), next = new Map<string, { prev: T[]; kept: T[] }>();
    lists.forEach(({ items, hold }, id) => {
        const st = state.current.get(id);
        let kept: T[] = [];
        if (hold && st) {
            kept = st.kept;
            const cut = items.length ? st.prev.findIndex(it => keyOf(it) === keyOf(items[0])) : -1;
            if (cut > 0) kept = [...kept, ...st.prev.slice(0, cut)];
            else if (cut < 0) kept = [];  // not the same history any more
            if (kept.length > maxKept) kept = [];  // bounded: the oldest rows are let go in one step
        }
        next.set(id, { prev: items.slice(), kept });
        shown.set(id, kept.length ? [...kept, ...items] : items);
    });
    React.useLayoutEffect(() => { state.current = next; });
    return shown;
}
