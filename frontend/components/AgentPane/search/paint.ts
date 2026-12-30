import { autorun } from "mobx";
import type { VirtualListHandle } from "@/components/toolkit/VirtualList";
import type { ChatSearchStore } from "./store";
import { matchRanges } from "./text";

const ALL = "chat-search", CURRENT = "chat-search-current";
const BAR_PX = 52;  // the field lies over the top of the list

// Marks the words in the rows on screen (CSS highlights: the rows' elements stay as they are) and brings the hit's words
// into view. Runs again whenever the rows change. Returns its end.
export function paintSearch(root: HTMLElement, search: ChatSearchStore, list: () => VirtualListHandle | null, firstKey: () => string | null): () => void {
    const marks = typeof Highlight === "function" && CSS.highlights ? CSS.highlights : null;  // an old browser shows no marks
    let serial = 0;  // the hit looked after
    let watched: HTMLElement | null = null;  // its row
    let placing = false;  // that row has a new height: the hit is to be placed
    let sought = false;  // the list went to a row not drawn yet
    let left = false;  // the user moved on their own: no more placing
    const place = (row: HTMLElement | null, current: Range | undefined) => {
        const hit = search.hit, scroller = root.querySelector<HTMLElement>(".virtual_list__scroller"), handle = list();
        if (!hit || !scroller || !handle || left || !scroller.clientHeight) return;
        const third = Math.round(scroller.clientHeight / 3);
        if (!row) {
            if (!sought) sought = handle.scrollToItem(hit.key, { offset: -third });  // false while the row is folded away
            return;
        }
        if (row.style.visibility === "hidden" || (row.parentElement?.style.visibility === "hidden")) return;  // tried again when it is shown
        placing = false;
        const view = scroller.getBoundingClientRect(), box = (current ?? row).getBoundingClientRect();
        if (box.top >= view.top + BAR_PX && box.bottom <= view.bottom) return;
        handle.scrollToItem(hit.key, { offset: box.top - row.getBoundingClientRect().top - third });
    };
    let roomy: HTMLElement | null = null;  // the chat's first row, moved down: it cannot be scrolled out from under the field
    const makeRoom = () => {
        const key = firstKey();
        const row = key === null ? null : root.querySelector<HTMLElement>(`.virtual_list__row[data-key="${CSS.escape(key)}"]`);
        if (row === roomy) return;
        if (roomy) roomy.style.paddingTop = "";
        if (row) row.style.paddingTop = `${BAR_PX}px`;
        roomy = row;
    };
    // Places the hit again whenever its row changes height (a folded part opens). Told after layout, and after the list's
    // own observer (made earlier) has given the list the new height: a scroll asked for before that stops at the old end.
    const resized = new ResizeObserver(() => { placing = true; paint(); });
    const watch = (row: HTMLElement | null) => {
        if (row === watched) return;
        resized.disconnect();
        if (row) resized.observe(row);
        watched = row;
    };
    const paint = () => {
        makeRoom();
        const { hit, text } = search;
        if (hit && hit.serial !== serial) {
            serial = hit.serial;
            watch(null);  // observed anew: it is told at once, also for the same row
            sought = left = false;
        }
        const others: Range[] = [];
        let current: Range | undefined, hitRow: HTMLElement | null = null;
        root.querySelectorAll<HTMLElement>(".virtual_list__row").forEach(row => {
            const ranges = matchRanges(row, text);
            if (hit && row.dataset.key === hit.key) {
                hitRow = row;
                current = ranges.shift();
            }
            others.push(...ranges);
        });
        marks?.set(ALL, new Highlight(...others));
        marks?.set(CURRENT, new Highlight(...(current ? [current] : [])));
        watch(hitRow);
        if (hit && (!hitRow || placing)) place(hitRow, current);
    };
    const moved = () => { left = true; };
    const events = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
    const scrolled = () => root.querySelector(".virtual_list__host");
    const userMoved = (e: Event) => { if (scrolled()?.contains(e.target as Node)) moved(); };
    events.forEach(name => root.addEventListener(name, userMoved, { capture: true, passive: true }));
    const observer = new MutationObserver(paint);
    observer.observe(root, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["style", "class"] });
    const stop = autorun(paint);
    return () => {
        stop();
        observer.disconnect();
        resized.disconnect();
        if (roomy) roomy.style.paddingTop = "";
        events.forEach(name => root.removeEventListener(name, userMoved, { capture: true }));
        marks?.delete(ALL);
        marks?.delete(CURRENT);
    };
}
