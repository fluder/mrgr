import React from "react";

// virtua's `shift` for the render in which rows were removed from the front of a list that sits at its history
// cap (the server drops the oldest in chunks, so that is a real count change): virtua then keeps the scroll
// position by removing the sizes of the dropped rows. Takes the row keys of one or more lists by id and returns the
// ids to pass `shift` for; `onTrim` gets the id and the number of dropped rows, so a saved index position can
// follow. Rows added in front (`prepended`, id -> their number) take `shift` too: virtua then moves the view by their
// height. Not set for appends or other changes.
export function useShiftOnTrim(lists: Map<string, string[]>, onTrim?: (id: string, removed: number, removedKeys: string[]) => void): Set<string> & { held: Map<string, number>; prepended: Map<string, number> } {
    const prev = React.useRef(new Map<string, string[]>());
    const [, again] = React.useState(0);
    const trimmed = new Map<string, number>();
    const dropped = new Map<string, string[]>();
    const held = new Map<string, number>();
    const prepended = new Map<string, number>();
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
        const added = before?.length && keys.length > before.length && keys[0] !== before[0] ? keys.indexOf(before[0]) : -1;
        if (added > 0) {
            // The same for rows added in front: virtua takes (new length - old length) as their number.
            const appended = keys.length - (before!.length + added);
            if (appended >= 0) prepended.set(id, added);
            if (appended > 0) held.set(id, appended);
        }
    });
    React.useLayoutEffect(() => {
        prev.current = lists;
        trimmed.forEach((removed, id) => onTrim?.(id, removed, dropped.get(id) ?? []));
        if (held.size) again(n => n + 1);
    });
    return Object.assign(new Set(trimmed.keys()), { held, prepended });
}
