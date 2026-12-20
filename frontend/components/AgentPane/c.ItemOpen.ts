import React from "react";

// Open / closed state of the expandable parts of a timeline row (tool output, "mrgr added"), kept in memory by a
// key made of the row's event id, so it survives the row leaving the virtualized list (unmount) and tab switches.
const opened = new Set<string>();

export function useItemOpen(key: string): [boolean, () => void] {
    const [open, setOpen] = React.useState(() => opened.has(key));
    const toggle = () => setOpen(was => {
        if (was) opened.delete(key); else opened.add(key);
        return !was;
    });
    return [open, toggle];
}

// Forget the open state of rows that left a session (tab closed, oldest items trimmed): keys are `<event id>:<part>`.
export function forgetItemOpen(eventIds: Iterable<string>) {
    const gone = new Set(eventIds);
    opened.forEach(key => { if (gone.has(key.slice(0, key.lastIndexOf(":")))) opened.delete(key); });
}
