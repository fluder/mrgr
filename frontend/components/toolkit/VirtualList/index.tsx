import React from "react";
import { VList, VListHandle } from "virtua";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { useKeyboardOverlap } from "@/components/toolkit/VirtualKeyboard/overlay";
import { useShiftOnTrim } from "./trim";
import { t } from "@/i18n";
import { RowScrollbar, rowAt } from "./c.RowScrollbar";
import "./s.virtual_list.css";
import { Icon } from "@/components/toolkit/Icon";

export * from "./trim";

const BOTTOM_EPS_PX = 4;
const HELD_EPS_PX = 1;  // with the mouse held, a selection that creeps up by a few px has left the end
const LINE_PX = 16;  // a wheel that counts in lines
const TOUCH_SLOP_PX = 8;  // a finger that moved less than this is a tap, not a drag
const UP_KEYS = ["PageUp", "ArrowUp", "Home"];
const OVERSCAN_PX = 600;
const END_ROWS = 30;  // rows at the end that a list following it mounts with: more than a screen of one-line rows
const SELECTION_ROWS = 300;  // rows a text selection keeps mounted at most: beyond that only those around the view
const AT_START_PX = 40;  // a list this close to its first row shows the spinner that lies over it
const WHEEL_GAP_MS = 200;  // wheel events further apart than this belong to different gestures
const TAP_W_PX = 54, TAP_H_PX = 45;  // the unseen tap area of the scroll button, centred on it
const NEAR_START_SCREENS = 2.5;  // this close to the first row the owner is asked for earlier ones

// Put a virtua list's scroller at its real bottom. scrollToIndex(last, end) rests on the sizes virtua has
// measured so far and lands up to a few hundred px short; the DOM scroll height is the truth. Rows near the bottom
// are measured as they appear and the height changes then: callers repeat this from the size change of the list
// content (ResizeObserver) and from the scroll event it causes, while following is wanted.
export function pinToBottom(scroller: HTMLElement | null | undefined) {
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
}

// Following the bottom is done by observers on the list content: they run after a new row has been measured.
// A follow on the row itself runs before that, scrolls by the height the list guessed for it and scrolls back: rows
// jump, and the top of the view is left blank for a moment. So `follow` is called only where no size change may come:
// the last row changed without the list growing (a capped history swaps the oldest row for the new one), or another
// list is shown (`listId`: it may have grown while nothing pinned it).
function useFollowLastItem(listId: string | undefined, lastKey: string | undefined, count: number, follow: () => void) {
    const prev = React.useRef({ listId, lastKey, count });
    React.useEffect(() => {
        const before = prev.current;
        prev.current = { listId, lastKey, count };
        if (listId !== before.listId || (lastKey !== before.lastKey && count <= before.count)) follow();
    }, [listId, lastKey, count]);
}

// Where a list was left, kept by the owner per list so a remounted list (e.g. a view
// switch) comes back the same: stuck lists at the bottom, scrolled-up lists at their offset.
// The place of a scrolled-up list is the row at the top of the view (by key: a capped history drops the oldest rows while the
// list is unmounted or hidden, so an index would point at another row) and the px offset into it (row sizes are
// estimates until measured, so a plain scroll offset does not come back to the same row).
export type ListAnchor = { key: string; inset: number };
export type ListMemo = { stuck: boolean; anchor: ListAnchor | null; side?: number };  // side: scrolled sideways by
// The owner's storage of one list's place: read once at mount, written while the list is used.
export type ListMemory = { read: () => ListMemo | undefined; write: (memo: ListMemo) => void };
// The storage of an owner that keeps the places of its lists in a map.
export const mapMemory = (memos: Map<string, ListMemo>, key: string): ListMemory => ({
    read: () => memos.get(key),
    write: memo => { memos.set(key, memo); },
});

// For a row's own control that makes the row taller under the reader's pointer: call it before the change. The list
// then stops following its end, so the clicked row stays where it is.
export const KeepPlaceContext = React.createContext<() => void>(() => {});

// Whether scrolling up at `target` moves the list: not from outside its scroller, and not while an element in between
// (a long output with its own scrollbar) can still scroll up itself.
function movesList(target: EventTarget, scroller: HTMLElement | null | undefined): boolean {
    if (!scroller || !scroller.contains(target as Node)) return false;
    for (let el = target as Element | null; el && el !== scroller; el = el.parentElement) {
        if (el.scrollTop > 0 && getComputedStyle(el).overflowY !== "hidden") return false;
    }
    return true;
}

// virtua draws every mounted row again on each of its own renders (every scroll step). As a memo component a row is
// drawn only when its item, place or the owner's render function changes (a render of the list's owner), and as an
// observer when something it read while drawing changes.
// `room`: the row has a fixed space above it (for the spinner of earlier rows), `loading`: the spinner is in it.
const ListRow = observer(function ListRow(props: { rowKey: string; item: any; index: number; className: string; room: boolean; loading: boolean; render: (item: any, index: number) => React.ReactNode }) {
    return (
        <div data-key={props.rowKey} className={props.room ? `${props.className} virtual_list__row--room` : props.className}>
            {props.loading && <div className="virtual_list__loading" role="status" aria-label={t("team_session_loading")} />}
            {props.render(props.item, props.index)}
        </div>
    );
});

// The owner's own class names, added to the list's (for its styles and lookups).
export type ListClassNames = { host?: string; scroller?: string; row?: string; button?: string };
const withClass = (base: string, extra?: string) => extra ? `${base} ${extra}` : base;

// What is in view: `rows` are all rows of the list, `first` and `last` index into them.
export type ListView<T> = { rows: T[]; first: number; last: number; following: boolean };

// What the owner can ask of the list through its ref.
export type VirtualListHandle<T = any> = {
    scrollToEnd: () => void;  // jump to the bottom and follow again, like the button
    // Stop following and put the row at the top of the view, `offset` px further down the list (negative: the row
    // ends up that far below the top). No-op for a key the list does not hold.
    scrollToItem: (key: string, options?: { offset?: number; smooth?: boolean }) => boolean;
    // Whether the whole row is in the view, less `insetPx` at its top.
    isRowInView: (key: string, insetPx?: number) => boolean;
    // The rows in the view less `insetPx` at its top and at its bottom; null while the list is hidden.
    view: (insetPx?: number) => ListView<T> | null;
    following: () => boolean;  // stays at the end as rows arrive
};

export type VirtualListProps<T> = {
    items: T[];
    itemKey: (item: T) => string;
    renderItem: (item: T, index: number) => React.ReactNode;
    testId: string;
    isFolded?: (item: T) => boolean;  // a row that renders nothing: the scrollbar does not count it
    memory?: ListMemory;  // where to keep the stuck / offset state across remounts
    onViewChange?: () => void;  // what `view` returns may have changed: a scroll, a size change, following on / off
    onTrim?: (removedKeys: string[]) => void;  // rows left the front of the list for good
    // The first row is near: within NEAR_START_SCREENS of a list scrolled up, or in a list whose rows do not fill it.
    // Called again and again while that holds, so the owner keeps to one request at a time. `byUser`: the user is
    // scrolling up right now (a failed request is worth another try).
    onNearStart?: (byUser: boolean, gesture: number) => void;
    // Earlier rows exist: a fixed room above the first row. Give or take it only together with rows put in front of that
    // row, or the row moves.
    startRoom?: boolean;
    alignEnd?: boolean;  // rows that do not fill the view lie at its bottom, not at its top
    // Earlier rows are on their way: a spinner in that room, or without one over a list that is at its first row.
    loadingStart?: boolean;
    // Rows after the last one are not here: the list never counts as at its end, asks for them as the last row comes near
    // (`onNearEnd`), and its way to the end is `onEnd`, which the owner answers with other rows.
    endOpen?: boolean;
    onNearEnd?: (gesture: number) => void;
    onEnd?: () => void;
    classNames?: ListClassNames;
    active?: boolean;  // false for a list beside the one in use: the find key is not meant for it
    // Rows may be wider than the view: the list scrolls sideways too, with a horizontal bar of the browser.
    sideways?: boolean;
    // Names how the rows are laid out (e.g. wrapped or not): with another value they are measured anew, at the same place.
    layoutKey?: string;
    // A click on the list gives it the focus, so that keys pressed then (PageUp) are known to the list and stop the
    // following, not only scroll it until the next row pins it back.
    focusable?: boolean;
    selectionRows?: number;  // another limit of the rows a text selection keeps mounted than SELECTION_ROWS
};

// A list follows its end until the user scrolls up: that stops it at the input itself (wheel, finger, key), so that no
// pin of ours takes back the rest of the movement. A move off the end that the user did not make (rows measured, removed
// or made shorter) is pinned back. The find key counts as the user's: the browser's find scrolls without input events.
function VirtualListView<T>(props: VirtualListProps<T>, ref: React.ForwardedRef<VirtualListHandle<T>>) {
    const { itemKey, renderItem, testId, memory, classNames } = props;
    const rowClass = withClass("virtual_list__row", classNames?.row);
    const items = props.items.some(it => it == null) ? props.items.filter(it => it != null) : props.items;  // a hole in the list must not take the whole view down
    const [memo] = React.useState(() => memory?.read());  // the state at mount
    const restoring = React.useRef(false);
    const listRef = React.useRef<VListHandle>(null);
    const hostRef = React.useRef<HTMLDivElement>(null);
    useKeyboardOverlap(hostRef);  // the list ends above the on-screen keyboard
    const endOpen = React.useRef(!!props.endOpen);  // read by the observers set up once
    endOpen.current = !!props.endOpen;
    const atBottom = React.useRef((memo?.stuck ?? true) && !props.endOpen);
    const [stuck, setStuck] = React.useState(atBottom.current);  // atBottom for rendering: shows the scroll-to-bottom button
    const lastOffset = React.useRef(-1);
    const dragging = React.useRef(false);  // the mouse is held on the list or on the scrollbar thumb: the moves are the user's
    const skippedPin = React.useRef(false);  // rows arrived during a selection drag: pinned at the release, if still following
    const anchor = React.useRef<ListAnchor | null>(memo && !memo.stuck ? memo.anchor : null);  // where the view is / is to be put
    const rows = items;
    // A trim of a list that follows the end cannot be taken by virtua without losing the measured size of a long last row
    // (see below): an owner that drops rows there does it in large steps.
    const trim = useShiftOnTrim(new Map([["list", rows.map(itemKey)]]), (_id, _removed, removedKeys) => props.onTrim?.(removedKeys));
    // `shift` keeps a READ position over a front trim. A list that follows the bottom has no position to keep, and virtua
    // cannot take a trim there: its row sizes are kept by index, a trim plus an append in one render is a plain count
    // change (or, with `shift`, a removal of estimated sizes), the measured size of the long last row is dropped and the
    // view is thrown far from the bottom. Such a list starts over: a fresh VList (new key) that pins to the end and
    // measures the rows near it, as on every mount.
    // Rows added in front take `shift` in a following list too: virtua would else give their sizes to the wrong rows.
    const trimmedAtBottom = trim.has("list") && atBottom.current;
    const shift = (trim.has("list") && !atBottom.current) || trim.prepended.has("list");
    const vlistKey = React.useRef(0);
    // Another layout changes every row's height: virtua's sizes are of no use, so the list starts over too. A list that
    // was scrolled up comes back to the top of its anchor row (the offset into that row was of the old layout).
    const layout = React.useRef(props.layoutKey);
    const relaid = layout.current !== props.layoutKey;
    const side = React.useRef(memo?.side ?? 0);  // how far the list is scrolled sideways: a fresh or remounted one goes there
    const refocus = React.useRef(false);  // the list that a fresh one replaces had the focus
    if (trimmedAtBottom || relaid) {
        layout.current = props.layoutKey;
        vlistKey.current++;
        // read in render: the old scroller still stands
        refocus.current = !!props.focusable && document.activeElement === hostRef.current?.querySelector(".virtual_list__scroller");
        if (relaid) side.current = 0;
        if (relaid) lastOffset.current = -1;  // nothing is known of the fresh list's place yet
        if (relaid && anchor.current) anchor.current = { key: anchor.current.key, inset: 0 };
    }
    const listRows = trim.held.has("list") && !trimmedAtBottom ? rows.slice(0, rows.length - trim.held.get("list")!) : rows;  // rows appended in the trimming render wait one render
    const { isFolded } = props;
    const shownRows = isFolded && rows.reduce<number[]>((shown, row, i) => { if (!isFolded(row)) shown.push(i); return shown; }, []);
    const rowKeys = React.useRef<string[]>([]);  // keys of the rows virtua shows, for the observers set up once
    rowKeys.current = listRows.map(itemKey);
    const shownItems = React.useRef<T[]>(listRows);  // the rows themselves, for `view`
    shownItems.current = listRows;
    const viewListener = React.useRef(props.onViewChange);  // the current one, for the observers set up once
    viewListener.current = props.onViewChange;
    const viewChanged = () => viewListener.current?.();
    // While a list scrolls, virtua keeps spare rows only ahead of the movement: a row behind it is removed the moment it
    // passes the edge of the view, and the screen (which scrolls ahead of the script, and can turn back with the finger)
    // shows an empty strip there. The rows within OVERSCAN_PX of the view, what an idle list has mounted anyway, are
    // therefore kept mounted on both sides. virtua reads `keepMounted` on each of its own renders, so the array is updated
    // in place (no render of ours per scroll event): the next scroll event renders with the rows noted by this one.
    // While a text selection starts in the list, one unbroken range is kept, which only grows (up to `selectionRows`): it
    // covers the selection's rows and every view since. A removed row's text is gone from the selection and a copy, and the selection's end can
    // jump with no scroll to follow (pointer events are off while the list scrolls).
    const kept = React.useRef<number[]>([]).current;
    const rowOf = (node: Node | null) => {  // the index of the row holding `node`, -1 outside the rows of this list
        const row = (node instanceof Element ? node : node?.parentElement)?.closest<HTMLElement>(".virtual_list__row");
        return row && scrollerOf()?.contains(row) ? rowKeys.current.indexOf(row.dataset.key!) : -1;
    };
    const keepAround = (h: VListHandle) => {
        const from = rowAt(h, h.scrollOffset - OVERSCAN_PX), to = rowAt(h, h.scrollOffset + h.viewportSize + OVERSCAN_PX);
        const selection = document.getSelection();
        const start = selection && !selection.isCollapsed ? rowOf(selection.anchorNode) : -1;
        const marks = start < 0 ? [from, to] : [from, to, start, rowOf(selection!.focusNode), ...kept].filter(i => i >= 0);
        let lo = Math.min(...marks), hi = Math.max(...marks);
        if (hi - lo >= (props.selectionRows ?? SELECTION_ROWS)) { lo = from; hi = to; }
        kept.length = 0;
        for (let i = lo; i <= hi; i++) kept.push(i);
    };
    // Rows added in front move the noted indexes along with their rows. Told by the key of the first row they were noted
    // for, so a render that is run twice moves them once.
    const keptFrom = React.useRef<string>();
    const moved = keptFrom.current === undefined ? 0 : rowKeys.current.indexOf(keptFrom.current);
    if (moved > 0) for (let i = 0; i < kept.length; i++) kept[i] += moved;
    keptFrom.current = rowKeys.current[0];
    // A fresh list renders from its first row and learns the row sizes only afterwards. One that follows its end mounts
    // the last rows at once, so the view has them as soon as it is put there.
    const seeded = React.useRef(-1);  // the VList (by key) the end rows were noted for
    const placing = React.useRef(false);  // a fresh list whose seeded rows are not all measured yet: they stay mounted
    if (seeded.current !== vlistKey.current && listRows.length) {
        seeded.current = vlistKey.current;
        kept.length = 0;
        // ... and one that is to come back to its place, the rows from that one on.
        const from = atBottom.current ? Math.max(0, listRows.length - END_ROWS) : anchor.current ? rowKeys.current.indexOf(anchor.current.key) : -1;
        placing.current = from >= 0;
        if (from >= 0) for (let i = from; i < Math.min(listRows.length, from + END_ROWS); i++) kept.push(i);
    }
    // A row appended to a following list is mounted in the commit that appends it: the pin that follows finds the row
    // there, not its still empty place.
    const last = listRows.length - 1;
    if (atBottom.current && last >= 0 && !kept.includes(last)) kept.push(last);
    const acted = React.useRef(false);  // the user (or the owner for them) moved the list since it was mounted
    const userSinceBottom = React.useRef(false);  // ... since our last pin to the end
    const finding = React.useRef(false);  // the find key was pressed: unlike the mark above, our pins do not clear this
    const leaving = React.useRef<false | "input" | "call">(false);  // stopped following (at an input or by the owner) and the scroll of it has not arrived yet
    const lastHeight = React.useRef(0);  // content height at the last scroll
    const touch = React.useRef({ x: 0, y: 0, moves: false });
    const scrollerOf = () => hostRef.current?.querySelector<HTMLElement>(".virtual_list__scroller");
    // The one test for a hidden list: without a width its sizes and its scrollTop (the browser resets it to 0) say
    // nothing, so no place is taken from it, saved or restored. Read from the DOM: a hide is seen by the scroll event
    // before any size observer, so a cached width is stale then.
    const laidOut = () => !!hostRef.current?.clientWidth;
    // Nothing is written before the user acted: a restore that lands elsewhere while rows are unmeasured must not
    // overwrite the saved place.
    const remember = () => {
        if (acted.current && laidOut()) memory?.write({ stuck: atBottom.current, anchor: anchor.current, ...(side.current ? { side: side.current } : null) });
    };
    const gesture = React.useRef(0);  // counts the user's gestures, for the owner asked for earlier rows
    const lastWheel = React.useRef(-Infinity);
    const userActed = () => {
        acted.current = true;
        userSinceBottom.current = true;
        restoring.current = false;
    };
    const noteAnchor = () => {
        const h = listRef.current;
        if (!h || !laidOut()) return;
        const index = rowAt(h, h.scrollOffset), key = rowKeys.current[index];
        if (key !== undefined) anchor.current = { key, inset: Math.max(0, h.scrollOffset - h.getItemOffset(index)) };
    };
    const leaveBottom = () => {
        if (!atBottom.current || !scrollerOf()?.scrollTop) return;  // a list with nothing above has nowhere to go
        atBottom.current = false;
        leaving.current = "input";
        noteAnchor();  // the button comes with the scroll: drawn before it, under the pointer, it would take the wheel
        remember();
    };
    const jumpToEnd = () => {
        if (props.endOpen && props.onEnd) { props.onEnd(); return; }
        acted.current = true;
        finding.current = false;
        leaving.current = false;
        restoring.current = false;  // a restore still waiting for its row would take the list back up
        atBottom.current = true;
        setStuck(true);
        remember();
        followEnd();
    };
    // The mouse is held and text of the list is selected: a pin would move the text from under the pointer.
    const selecting = () => {
        const selection = dragging.current ? document.getSelection() : null;
        return !!selection && !selection.isCollapsed && !!scrollerOf()?.contains(selection.anchorNode);
    };
    const followEnd = () => {
        if (!atBottom.current) return;
        if (!placing.current && selecting()) { skippedPin.current = true; return; }  // a fresh list still gets to its end
        userSinceBottom.current = false;
        pinToBottom(scrollerOf());
    };
    const scrollToItem = (key: string, options: { offset?: number; smooth?: boolean } = {}) => {
        const h = listRef.current, index = rowKeys.current.indexOf(key);
        if (!h || index < 0) return false;
        const { offset = 0, smooth = false } = options;
        acted.current = true;
        restoring.current = false;
        leaving.current = "call";  // until its scroll arrives, being at the end does not count
        atBottom.current = false;
        setStuck(false);
        anchor.current = { key, inset: Math.max(0, offset) };
        remember();
        h.scrollToIndex(index, { align: "start", offset, smooth });
        return true;
    };
    const isRowInView = (key: string, insetPx = 0) => {
        const el = scrollerOf(), row = el?.querySelector(`[data-key="${CSS.escape(key)}"]`);
        if (!el || !row) return false;
        const within = el.getBoundingClientRect(), box = row.getBoundingClientRect();
        return box.top >= within.top + insetPx && box.bottom <= within.bottom;
    };
    const view = (insetPx = 0): ListView<T> | null => {
        const h = listRef.current, d = dims.current;  // cached sizes: callable from the scroll path without a layout read
        if (!h || !d || !laidOut() || !shownItems.current.length) return null;
        const top = h.scrollOffset - (props.alignEnd ? Math.max(0, d.ch - h.scrollSize) : 0);  // short rows lie at the bottom
        const first = rowAt(h, top + insetPx), last = rowAt(h, top + d.ch - insetPx);
        return { rows: shownItems.current, first, last, following: atBottom.current };
    };
    React.useImperativeHandle(ref, () => ({ scrollToEnd: jumpToEnd, scrollToItem, isRowInView, view, following: () => atBottom.current }));
    const keepPlace = () => {
        if (!listRef.current) return;
        noteAnchor();
        acted.current = true;
        atBottom.current = false;  // a list that still ends in view after the change follows again (syncBottom)
        setStuck(false);
        remember();
    };
    React.useLayoutEffect(() => { if (trimmedAtBottom) { lastOffset.current = -1; followEnd(); } });
    useFollowLastItem(testId, items.length ? itemKey(items[items.length - 1]) : undefined, rows.length, () => { if (atBottom.current) followEnd(); });
    // virtua hides a row until it has measured it, and a list of estimated sizes can pass for one that is in place.
    const measured = () => {
        const rows = Array.from(scrollerOf()?.firstElementChild?.children ?? []) as HTMLElement[];
        return rows.length > 0 && rows.every(row => row.style.visibility !== "hidden");
    };
    const [atStart, setAtStart] = React.useState(false);
    // `offset` is the scroller's: virtua's from the scroll path (no layout read), the DOM's right after rows were added,
    // where virtua has moved the scroller but not yet heard of it.
    const checkStart = (byUser: boolean, offset?: number) => {
        const h = listRef.current;
        if (!props.onNearStart || !h || restoring.current || !laidOut() || !h.viewportSize) return;
        const el = offset === undefined ? scrollerOf() : null;
        const distance = (offset ?? el?.scrollTop ?? 0) - h.getItemOffset(0);  // from the top of the view to the first row
        if (props.loadingStart && !props.startRoom) setAtStart(distance < AT_START_PX);
        // A list at its end asks only when its rows leave room: sizes not measured yet must not count as that.
        const near = atBottom.current
            ? measured() && h.scrollSize <= h.viewportSize + 1
            : distance < NEAR_START_SCREENS * h.viewportSize;
        if (near) props.onNearStart(byUser, gesture.current);
        if (!endOpen.current) return;
        const below = h.scrollSize - (offset ?? el?.scrollTop ?? scrollerOf()?.scrollTop ?? 0) - h.viewportSize;
        if (below < NEAR_START_SCREENS * h.viewportSize) props.onNearEnd?.(gesture.current);
    };
    const startCheck = React.useRef(checkStart);  // the current one, for the observers set up once
    startCheck.current = checkStart;
    React.useEffect(() => startCheck.current(false), [listRows.length, rowKeys.current[0], !!props.onNearStart, !!props.loadingStart, props.endOpen ? rowKeys.current[rowKeys.current.length - 1] : undefined, !!props.endOpen]);
    // A list that was scrolled up comes back at its anchor row. virtua ignores scroll commands until it has measured
    // rows, so the restore is repeated on the size changes of the list content (see the observer below) until the
    // anchor holds, or the user acts on the list.
    const restoreAnchor = () => {
        const h = listRef.current, a = anchor.current, keys = rowKeys.current;
        if (!h || !a || !keys.length) { restoring.current = false; return; }
        if (!laidOut()) return;
        // The anchor row may have been dropped from the front meanwhile: the oldest row left is the nearest place.
        const found = keys.indexOf(a.key);
        const index = found < 0 ? 0 : found, inset = found < 0 ? 0 : a.inset;
        h.scrollToIndex(index, { align: "start", offset: inset });
        // Done when the anchor holds, or when it lies in the last screenful and the list can only end at its bottom.
        const holds = h.findItemIndex(h.scrollOffset) === index && Math.abs(h.scrollOffset - h.getItemOffset(index) - inset) <= 2;
        const clamped = h.getItemOffset(index) + inset >= h.scrollSize - h.viewportSize - BOTTOM_EPS_PX && h.scrollOffset >= h.scrollSize - h.viewportSize - BOTTOM_EPS_PX;
        if ((holds || clamped) && measured()) {
            lastOffset.current = h.scrollOffset;
            restoring.current = false;
            syncBottom();  // a restore that ends at the bottom is following again
        }
    };
    const atEndEps = () => dragging.current ? HELD_EPS_PX : BOTTOM_EPS_PX;
    // The button is for a list that is not stuck: a list that ended at the bottom without a scroll event
    // (content shrank) is stuck again; the DOM decides. A hidden list tells nothing: hidden by width only, it keeps its
    // height and reads as at the bottom.
    const syncBottom = () => {
        const el = scrollerOf();
        if (endOpen.current || leaving.current || !el || !laidOut() || el.scrollHeight - el.clientHeight - el.scrollTop > atEndEps()) return;
        atBottom.current = true;
        setStuck(true);
        remember();
    };
    // Sizes read in the size-observer paths (layout clean) and used by the scroll path, which runs right after the list
    // library's React update (a layout read there is a forced style / layout). Far from the bottom the cached sizes decide.
    const dims = React.useRef<{ ch: number; sh: number } | null>(null);
    const refreshDims = () => {
        const el = hostRef.current?.querySelector<HTMLElement>(".virtual_list__scroller");
        if (el && laidOut()) dims.current = { ch: el.clientHeight, sh: el.scrollHeight };
    };
    const onListScroll = () => {
        const h = listRef.current;
        if (!h || !laidOut()) return;
        if (!dims.current) refreshDims();
        const d = dims.current;
        if (!d) return;
        if (!placing.current) keepAround(h);  // the first scroll events come before the seeded rows are measured
        if (restoring.current) return;
        if (h.scrollOffset === lastOffset.current) return;  // growth under a still scrollTop is not leaving the bottom
        const before = lastOffset.current;
        lastOffset.current = h.scrollOffset;
        noteAnchor();
        // The DOM is the truth: virtua's viewport size lags the scroll event after a viewport resize.
        // A following list reads the DOM: its content can shrink a lot at once (folded lines), leaving the cached height stale.
        const far = !atBottom.current && d.sh - d.ch - h.scrollOffset > 400;  // far from the bottom by the cached sizes: no DOM read
        const el = far ? null : hostRef.current!.querySelector<HTMLElement>(".virtual_list__scroller");
        const at = far || endOpen.current ? false : el ? el.scrollHeight - el.clientHeight - el.scrollTop <= atEndEps() : h.scrollOffset + h.viewportSize >= h.scrollSize - atEndEps();
        const height = el ? el.scrollHeight : d.sh, shrunk = height < lastHeight.current;
        lastHeight.current = height;
        const up = h.scrollOffset < before;
        // The scroll of an earlier pin can arrive after the input that stopped the following, before the input has
        // moved the list: still at the end, but not the user coming back to it.
        if (leaving.current === "input" && at && !up) return;
        leaving.current = false;
        if (!at && atBottom.current && !up && selecting()) return;  // rows not pinned yet are not the user leaving
        // A following list that is off its end without the user having left it: our own follow landing short on a row
        // whose size was still estimated (a downward move; also the first event of a fresh list, before = -1), or the
        // list moving by itself (content got shorter, or nothing was done to it since our last pin). Keep following.
        // A held button changes none of this by itself: only an upward move with it, or its selection, is the user's.
        if (!at && atBottom.current && (!up || (!finding.current && (shrunk ? !selecting() : !dragging.current && !userSinceBottom.current)))) { followEnd(); return; }
        atBottom.current = at && (atBottom.current || !up);  // moving up is not arriving at the end
        setStuck(atBottom.current);
        remember();
        checkStart(up && !shrunk && userSinceBottom.current, h.scrollOffset);
    };
    // A list is as wide as its mounted rows, and a fresh one mounts only some of them: the browser would cut the place
    // short. So while scrolled sideways the content is at least as wide as that place needs.
    const holdSide = (el: HTMLElement) => {
        const content = el.firstElementChild as HTMLElement | null;
        if (content) content.style.minWidth = side.current ? `${side.current + el.clientWidth}px` : "";
    };
    // virtua tells of vertical moves only. Scroll events do not bubble: taken on their way down.
    const onSideScroll = (e: React.UIEvent) => {
        const el = scrollerOf();
        if (!el || e.target !== el || !laidOut() || el.scrollLeft === side.current) return;
        side.current = el.scrollLeft;
        holdSide(el);
        remember();
    };
    const onWheel = (e: React.WheelEvent) => {
        if (e.timeStamp - lastWheel.current > WHEEL_GAP_MS) gesture.current++;
        lastWheel.current = e.timeStamp;
        userActed();
        finding.current = false;
        const el = scrollerOf();
        if (e.deltaY > 0) leaving.current = false;
        // In a list that scrolls sideways a wheel that goes mostly sideways (or with shift) is not a move up.
        else if (e.deltaY < 0 && !e.ctrlKey && !(props.sideways && (e.shiftKey || Math.abs(e.deltaX) >= -e.deltaY)) && movesList(e.target, el)) { leaveBottom(); checkStart(true); }  // at the top no scroll follows
        // The button lies over the list but outside its scroller, so the browser does not scroll the list for a wheel on it.
        if (el && !e.ctrlKey && (e.target as Element).closest(".virtual_list__scroll_btn")) el.scrollTop += e.deltaY * (e.deltaMode === 1 ? LINE_PX : 1);
    };
    // On touch screens a tap a little beside the button is a tap on it, not on the row behind. Caught on the click, with
    // no layer over the list: the button lies outside the scroller, so a finger drag starting on one would not scroll.
    const onClickCapture = (e: React.MouseEvent) => {
        const button = hostRef.current?.querySelector(":scope > .virtual_list__scroll_btn");
        if (!button || !e.currentTarget.contains(e.target as Node) || !window.matchMedia("(pointer: coarse)").matches) return;
        const r = button.getBoundingClientRect();
        if (Math.abs(e.clientX - (r.left + r.right) / 2) > TAP_W_PX / 2 || Math.abs(e.clientY - (r.top + r.bottom) / 2) > TAP_H_PX / 2) return;
        e.preventDefault();
        e.stopPropagation();
        jumpToEnd();
    };
    const onTouchStart = (e: React.TouchEvent) => {
        gesture.current++;
        userActed();
        finding.current = false;
        const at = e.touches[0];
        touch.current = { x: at?.clientX ?? 0, y: at?.clientY ?? 0, moves: movesList(e.target, scrollerOf()) };
    };
    const onTouchMove = (e: React.TouchEvent) => {
        const at = e.touches[0], from = touch.current;
        if (!at || !from.moves) return;
        from.y = Math.min(from.y, at.clientY);  // measured from the highest point of the finger
        const down = at.clientY - from.y;
        if (down > TOUCH_SLOP_PX && down > Math.abs(at.clientX - from.x)) { leaveBottom(); checkStart(true); }
    };
    const onTouchEnd = () => {
        if (!leaving.current) return;
        leaving.current = false;
        syncBottom();  // the finger did not move the list after all
    };
    const onKeyDown = (e: React.KeyboardEvent) => {
        if (!e.repeat) gesture.current++;
        userActed();
        const typing = (e.target as Element).closest("input, textarea, select");
        const tabKey = e.key === "PageUp" && (e.ctrlKey || e.altKey || e.metaKey);  // the browser's, e.g. a switch of its tabs
        if (UP_KEYS.includes(e.key) && !tabKey && !typing && movesList(e.target, scrollerOf())) { leaveBottom(); checkStart(true); }
    };
    // A held mouse button may be selecting text, which scrolls the list at its edges without any other input.
    const onPointerDown = (e: React.PointerEvent) => {
        gesture.current++;
        userActed();
        if (e.pointerType === "mouse" && e.button === 0) dragging.current = true;
    };
    React.useEffect(() => {
        const release = (e: Event) => {
            if (e.type === "blur" && e.target !== window) return;  // an element losing focus, as the composer does at a press on the list
            dragging.current = false;
            if (!skippedPin.current) return;
            skippedPin.current = false;
            followEnd();  // only refs inside: the first render's one will do
        };
        const events = ["pointerup", "pointercancel", "blur"];
        events.forEach(name => window.addEventListener(name, release, true));
        return () => events.forEach(name => window.removeEventListener(name, release, true));
    }, []);
    const active = React.useRef(props.active);
    active.current = props.active;
    React.useEffect(() => {
        const onFindKey = (e: KeyboardEvent) => {
            const find = ((e.ctrlKey || e.metaKey) && (e.key === "f" || e.key === "g")) || e.key === "F3";
            if (!find || active.current === false || !laidOut()) return;
            userActed();
            finding.current = true;
        };
        document.addEventListener("keydown", onFindKey, true);
        return () => document.removeEventListener("keydown", onFindKey, true);
    }, []);
    React.useLayoutEffect(viewChanged, [stuck]);
    // The end of a following list, before anything is painted. virtua writes the list's height as soon as it has measured
    // a new or grown row; the size observer below hears of that one frame late (it watches an element above the rows
    // virtua observes), and that frame would show a gap under the last row. A fresh list is pinned on every style change
    // of its rows too: virtua hides a row until it is measured, and with none hidden the list is in place. From then on
    // only a change of the height counts (virtua also writes other styles of the same element while it scrolls).
    React.useLayoutEffect(() => {
        const inner = hostRef.current?.querySelector<HTMLElement>(".virtual_list__scroller > div");
        if (!inner) return;
        followEnd();
        let placed = false, height = inner.style.height;
        const mo = new MutationObserver(() => {
            const grown = inner.style.height !== height;
            height = inner.style.height;
            if (!placed || grown) followEnd();
            if (placed) return;
            const rows = Array.from(inner.children) as HTMLElement[];
            if (rows.length && rows.every(row => row.style.visibility !== "hidden")) {
                placed = true;
                placing.current = false;
                mo.disconnect();
                mo.observe(inner, { attributes: true, attributeFilter: ["style"] });
            }
        });
        mo.observe(inner, { subtree: true, attributes: true, attributeFilter: ["style"] });
        return () => mo.disconnect();
    }, [vlistKey.current]);
    React.useLayoutEffect(() => {
        const el = scrollerOf();
        if (el && props.sideways && side.current) {
            holdSide(el);
            el.scrollLeft = side.current;
        }
        if (el && refocus.current) el.focus({ preventScroll: true });
    }, [vlistKey.current]);
    React.useEffect(() => {
        if (atBottom.current) followEnd();
        else if (anchor.current) { restoring.current = true; restoreAnchor(); }
        const inner = hostRef.current?.querySelector(".virtual_list__scroller > div");
        if (!inner) return;
        refreshDims();
        const ro = new ResizeObserver(() => {
            refreshDims();
            if (atBottom.current) followEnd();
            else if (restoring.current) restoreAnchor();
            else syncBottom();
            viewChanged();
            startCheck.current(false);
        });
        ro.observe(inner);
        return () => ro.disconnect();
    }, [vlistKey.current]);  // observers follow the list element: a fresh VList needs them again

    // The view stays mounted while hidden and the browser resets the scrollTop of hidden lists: restore it on show.
    React.useEffect(() => {
        const el = hostRef.current;
        if (!el) return;
        let shown = laidOut();
        const ro = new ResizeObserver(() => {
            refreshDims();
            const nowShown = laidOut();
            if (nowShown && !shown) {
                if (atBottom.current) followEnd();
                else if (anchor.current) { restoring.current = true; restoreAnchor(); }
            } else if (restoring.current) restoreAnchor();
            else if (nowShown && atBottom.current) followEnd();  // the viewport changed size (on-screen keyboard in / out): a following list stays at its end
            shown = nowShown;
            viewChanged();
            startCheck.current(false);
        });
        ro.observe(el);
        return () => ro.disconnect();
    }, []);

    const scrollerClass = [
        "virtual_list__scroller", props.alignEnd && "virtual_list__scroller--end",
        props.sideways && "virtual_list__scroller--sideways",
    ].filter(Boolean).join(" ");

    return (
        <div className={withClass("virtual_list__host", classNames?.host)} data-testid={testId} ref={hostRef} data-following={stuck || undefined}
             onScrollCapture={props.sideways ? onSideScroll : undefined}
             onWheel={onWheel} onClickCapture={onClickCapture} onPointerDown={onPointerDown} onKeyDown={onKeyDown}
             onTouchStart={onTouchStart} onTouchMove={onTouchMove} onTouchEnd={onTouchEnd} onTouchCancel={onTouchEnd}>
            <KeepPlaceContext.Provider value={keepPlace}>
            <VList
                key={vlistKey.current}
                ref={listRef}
                className={withClass(scrollerClass, classNames?.scroller)}
                data={listRows}
                tabIndex={props.focusable ? -1 : undefined}
                shift={shift}
                bufferSize={OVERSCAN_PX}
                keepMounted={kept}
                onScroll={() => {
                    onListScroll();
                    viewChanged();
                }}
            >
                {(item, index) => <ListRow key={itemKey(item)} rowKey={itemKey(item)} item={item} index={index} className={rowClass} room={index === 0 && !!props.startRoom} loading={index === 0 && !!props.startRoom && !!props.loadingStart} render={renderItem} />}
            </VList>
            </KeepPlaceContext.Provider>
            {props.loadingStart && !props.startRoom && atStart && <div className="virtual_list__loading virtual_list__loading--over" role="status" aria-label={t("team_session_loading")} />}
            <RowScrollbar getList={() => listRef.current} count={rows.length} shownRows={shownRows} onEnd={jumpToEnd} onDrag={(on) => { dragging.current = on; }} />
            {!stuck && (
                <Clickable onClick={jumpToEnd}>
                    <button className={withClass("virtual_list__scroll_btn", classNames?.button)} aria-label="Scroll to bottom"><Icon name="arrow-down" line /></button>
                </Clickable>
            )}
        </div>
    );
}

// A virtualized list that starts at the bottom and follows new rows while it stays there (virtua has no
// followOutput), with a button back to the bottom. It knows only rows, their keys and how to draw one.
export const VirtualList = React.forwardRef(VirtualListView) as <T>(props: VirtualListProps<T> & React.RefAttributes<VirtualListHandle<T>>) => React.ReactElement;
