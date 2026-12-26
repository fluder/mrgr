// Pinned messages of a chat: which pin the bar shows. Pins are walked newest first.

export interface Pin {
    id: string;    // the message's id
    n: number;     // its number in the chat: grows along it and never changes
    text: string;  // its start
}

export const MAX_PINS = 50;

const newestFirst = <T extends Pin>(pins: T[]) => [...pins].sort((a, b) => b.n - a.n);

// The pin for the bar: the newest one not above `from` (null: the newest of all). A pin that is gone so gives way to
// the next older one, and past the oldest to the newest.
export function shownPin<T extends Pin>(pins: T[], from: number | null): { pin: T; index: number; older: T | null } | null {
    const sorted = newestFirst(pins);
    if (!sorted.length) return null;
    const found = from === null ? 0 : sorted.findIndex(p => p.n <= from);
    const index = Math.max(0, found);
    return { pin: sorted[index], index, older: sorted[index + 1] ?? null };
}
