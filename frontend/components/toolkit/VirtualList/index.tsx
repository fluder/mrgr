import React from "react";
import { VList, VListHandle } from "virtua";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { useKeyboardOverlap } from "@/components/toolkit/VirtualKeyboard/overlay";
import { useHeldFront, useShiftOnTrim } from "./trim";
import { RowScrollbar } from "./c.RowScrollbar";
import "./s.virtual_list.css";

export * from "./trim";
export { RowScrollbar };

const BOTTOM_EPS_PX = 4;
const OVERSCAN_PX = 600;
export const MAX_HELD_ROWS = 300;

// Put a virtua list's scroller at its real bottom. scrollToIndex(last, end) rests on the sizes virtua has
// measured so far and lands up to a few hundred px short; the DOM scroll height is the truth. Rows near the bottom
// are measured as they appear and the height changes then: callers repeat this from the size change of the list
// content (ResizeObserver) and from the scroll event it causes, while following is wanted.
export function pinToBottom(scroller: HTMLElement | null | undefined) {
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
}

// Following the bottom is done by size observers on the list content: they run after a new row has been measured.
// A follow on the row itself runs before that, scrolls by the height the list guessed for it and scrolls back: rows
// jump, and the top of the view is left blank for a moment. So `follow` is called only where no size change may come:
// the last row changed without the list growing (a capped history swaps the oldest row for the new one), or another
// list is shown (`listId`: it may have grown while nothing pinned it).
export function useFollowLastItem(listId: string | undefined, lastKey: string | undefined, count: number, follow: () => void) {
    const prev = React.useRef({ listId, lastKey, count });
    React.useEffect(() => {
        const before = prev.current;
        prev.current = { listId, lastKey, count };
        if (listId !== before.listId || (lastKey !== before.lastKey && count <= before.count)) follow();
    }, [listId, lastKey, count]);
}

// Where a list was left, kept by the owner in memory per list so a remounted list (e.g. a view
// switch) comes back the same: stuck lists at the bottom, scrolled-up lists at their offset.
// The place of a scrolled-up list is the row at the top of the view (by key: a capped history drops the oldest rows while the
// list is unmounted or hidden, so an index would point at another row) and the px offset into it (row sizes are
// estimates until measured, so a plain scroll offset does not come back to the same row).
export type ListAnchor = { key: string; inset: number };
export type ListMemo = { stuck: boolean; anchor: ListAnchor | null };

// For a row's own control that makes the row taller under the reader's pointer: call it before the change. The list
// then stops following its end, so the clicked row stays where it is.
export const KeepPlaceContext = React.createContext<() => void>(() => {});

// virtua draws every mounted row again on each of its own renders (every scroll step). As a memo component a row is
// drawn only when its item, place or the owner's render function changes (a render of the list's owner), and as an
// observer when something it read while drawing changes.
const ListRow = observer(function ListRow(props: { rowKey: string; item: any; index: number; className: string; render: (item: any, index: number) => React.ReactNode }) {
    return <div data-key={props.rowKey} className={props.className}>{props.render(props.item, props.index)}</div>;
});

// The owner's own class names, added to the list's (for its styles and lookups).
export type ListClassNames = { host?: string; scroller?: string; row?: string; button?: string };
const withClass = (base: string, extra?: string) => extra ? `${base} ${extra}` : base;

// What the owner can ask of the list through its ref.
export type VirtualListHandle = {
    scrollToEnd: () => void;  // jump to the bottom and follow again, like the button
};

export type VirtualListProps<T> = {
    items: T[];
    itemKey: (item: T) => string;
    renderItem: (item: T, index: number) => React.ReactNode;
    testId: string;
    isFolded?: (item: T) => boolean;  // a row that renders nothing: the scrollbar does not count it
    memory?: { memos: Map<string, ListMemo>; key: string };  // where to keep the stuck / offset state across remounts
    classNames?: ListClassNames;
};

function VirtualListView<T>(props: VirtualListProps<T>, ref: React.ForwardedRef<VirtualListHandle>) {
    const { itemKey, renderItem, testId, memory, classNames } = props;
    const rowClass = withClass("virtual_list__row", classNames?.row);
    const items = props.items.some(it => it == null) ? props.items.filter(it => it != null) : props.items;  // a hole in the list must not take the whole view down
    const memo = React.useRef(memory?.memos.get(memory.key)).current;  // the state at mount
    const restoring = React.useRef(false);
    const listRef = React.useRef<VListHandle>(null);
    const hostRef = React.useRef<HTMLDivElement>(null);
    useKeyboardOverlap(hostRef);  // the list ends above the on-screen keyboard
    const atBottom = React.useRef(memo?.stuck ?? true);
    const [stuck, setStuck] = React.useState(atBottom.current);  // atBottom for rendering: shows the scroll-to-bottom button
    const lastOffset = React.useRef(-1);
    const dragging = React.useRef(false);  // the scrollbar thumb is being dragged: its moves are the user's
    const anchor = React.useRef<ListAnchor | null>(memo && !memo.stuck ? memo.anchor : null);  // where the view is / is to be put
    // The rows the owner dropped from the front stay (bounded by MAX_HELD_ROWS) whether the reader is above or at the bottom: a trim of a list
    // that follows the bottom cannot be taken by virtua without losing the measured size of a long last row, so it is
    // not done on every arrival but once per MAX_HELD_ROWS dropped rows.
    const rows = useHeldFront(new Map([["list", { items, hold: true }]]), itemKey, MAX_HELD_ROWS).get("list")!;
    const trim = useShiftOnTrim(new Map([["list", rows.map(itemKey)]]));
    // `shift` keeps a READ position over a front trim. A list that follows the bottom has no position to keep, and virtua
    // cannot take a trim there: its row sizes are kept by index, a trim plus an append in one render is a plain count
    // change (or, with `shift`, a removal of estimated sizes), the measured size of the long last row is dropped and the
    // view is thrown far from the bottom. Such a list starts over: a fresh VList (new key) that pins to the end and
    // measures the rows near it, as on every mount.
    const trimmedAtBottom = trim.has("list") && atBottom.current, shift = trim.has("list") && !atBottom.current;
    const vlistKey = React.useRef(0);
    if (trimmedAtBottom) vlistKey.current++;
    const listRows = trim.held.has("list") && !trimmedAtBottom ? rows.slice(0, rows.length - trim.held.get("list")!) : rows;  // rows appended in the trimming render wait one render
    const { isFolded } = props;
    const shownRows = isFolded && rows.reduce<number[]>((shown, row, i) => { if (!isFolded(row)) shown.push(i); return shown; }, []);
    const rowKeys = React.useRef<string[]>([]);  // keys of the rows virtua shows, for the observers set up once
    rowKeys.current = listRows.map(itemKey);
    // While a list scrolls, virtua keeps spare rows only ahead of the movement: a row behind it is removed the moment it
    // passes the edge of the view, and the screen (which scrolls ahead of the script, and can turn back with the finger)
    // shows an empty strip there. The rows within OVERSCAN_PX of the view, what an idle list has mounted anyway, are
    // therefore kept mounted on both sides. virtua reads `keepMounted` on each of its own renders, so the array is updated
    // in place (no render of ours per scroll event): the next scroll event renders with the rows noted by this one.
    const kept = React.useRef<number[]>([]).current;
    const keepAround = (h: VListHandle) => {
        const from = h.findItemIndex(h.scrollOffset - OVERSCAN_PX), to = h.findItemIndex(h.scrollOffset + h.viewportSize + OVERSCAN_PX);
        kept.length = 0;
        for (let i = from; i <= to; i++) kept.push(i);
    };
    const remember = () => memory?.memos.set(memory.key, { stuck: atBottom.current, anchor: anchor.current });
    const jumpToEnd = () => {
        atBottom.current = true;
        setStuck(true);
        remember();
        followEnd();
    };
    const followEnd = () => { if (atBottom.current) pinToBottom(hostRef.current?.querySelector<HTMLElement>(".virtual_list__scroller")); };
    React.useImperativeHandle(ref, () => ({ scrollToEnd: jumpToEnd }));
    const keepPlace = () => {
        const h = listRef.current;
        if (!h) return;
        const index = h.findItemIndex(h.scrollOffset), key = rowKeys.current[index];
        if (key !== undefined) anchor.current = { key, inset: Math.max(0, h.scrollOffset - h.getItemOffset(index)) };
        atBottom.current = false;  // a list that still ends in view after the change follows again (syncBottom)
        setStuck(false);
        remember();
    };
    React.useLayoutEffect(() => { if (trimmedAtBottom) { lastOffset.current = -1; followEnd(); } });
    useFollowLastItem(testId, items.length ? itemKey(items[items.length - 1]) : undefined, rows.length, () => { if (atBottom.current) followEnd(); });
    // A list that was scrolled up comes back at its anchor row. virtua ignores scroll commands until it has measured
    // rows, so the restore is repeated on the size changes of the list content (see the observer below) until the
    // anchor holds, or the user acts on the list.
    const restoreAnchor = () => {
        const h = listRef.current, a = anchor.current, keys = rowKeys.current;
        if (!h || !a || !keys.length) { restoring.current = false; return; }
        // The anchor row may have been dropped from the front meanwhile: the oldest row left is the nearest place.
        const found = keys.indexOf(a.key);
        const index = found < 0 ? 0 : found, inset = found < 0 ? 0 : a.inset;
        h.scrollToIndex(index, { align: "start", offset: inset });
        // Done when the anchor holds, or when it lies in the last screenful and the list can only end at its bottom.
        const holds = h.findItemIndex(h.scrollOffset) === index && Math.abs(h.scrollOffset - h.getItemOffset(index) - inset) <= 2;
        const clamped = h.getItemOffset(index) + inset >= h.scrollSize - h.viewportSize - BOTTOM_EPS_PX && h.scrollOffset >= h.scrollSize - h.viewportSize - BOTTOM_EPS_PX;
        if (holds || clamped) {
            lastOffset.current = h.scrollOffset;
            restoring.current = false;
            syncBottom();  // a restore that ends at the bottom is following again
        }
    };
    // The button shows exactly when the list is not stuck: a list that ended at the bottom without a scroll event
    // (content shrank) is stuck again; the DOM decides.
    const syncBottom = () => {
        const el = hostRef.current?.querySelector<HTMLElement>(".virtual_list__scroller");
        if (!el || !el.clientHeight || el.scrollHeight - el.clientHeight - el.scrollTop > BOTTOM_EPS_PX) return;
        atBottom.current = true;
        setStuck(true);
        remember();
    };
    // Sizes read in the size-observer paths (layout clean) and used by the scroll path, which runs right after the list
    // library's React update (a layout read there is a forced style / layout). Far from the bottom the cached sizes decide.
    const dims = React.useRef<{ w: number; ch: number; sh: number } | null>(null);
    const refreshDims = () => {
        const el = hostRef.current?.querySelector<HTMLElement>(".virtual_list__scroller");
        if (el && hostRef.current) dims.current = { w: hostRef.current.clientWidth, ch: el.clientHeight, sh: el.scrollHeight };
    };
    const endRestore = () => { restoring.current = false; };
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
        });
        ro.observe(inner);
        return () => ro.disconnect();
    }, [vlistKey.current]);  // observers follow the list element: a fresh VList needs them again

    // The view stays mounted while hidden and the browser resets the scrollTop of hidden lists: restore it on show.
    React.useEffect(() => {
        const el = hostRef.current;
        if (!el) return;
        let shown = el.clientWidth > 0;
        const ro = new ResizeObserver(() => {
            refreshDims();
            const nowShown = el.clientWidth > 0;
            if (nowShown && !shown) {
                if (atBottom.current) followEnd();
                else if (anchor.current) { restoring.current = true; restoreAnchor(); }
            } else if (restoring.current) restoreAnchor();
            else if (nowShown && atBottom.current) followEnd();  // the viewport changed size (on-screen keyboard in / out): a following list stays at its end
            shown = nowShown;
        });
        ro.observe(el);
        return () => ro.disconnect();
    }, []);

    return (
        <div className={withClass("virtual_list__host", classNames?.host)} data-testid={testId} ref={hostRef}
             onWheel={endRestore} onPointerDown={endRestore} onTouchStart={endRestore} onKeyDown={endRestore}>
            <KeepPlaceContext.Provider value={keepPlace}>
            <VList
                key={vlistKey.current}
                ref={listRef}
                className={withClass("virtual_list__scroller", classNames?.scroller)}
                data={listRows}
                shift={shift}
                bufferSize={OVERSCAN_PX}
                keepMounted={kept}
                onScroll={() => {
                    const h = listRef.current;
                    // Hidden (width 0; the height stays): the browser resets scrollTop to 0 before any observer sees the hide.
                    if (!dims.current) refreshDims();
                    const d = dims.current;
                    if (!h || !d?.w) return;
                    keepAround(h);
                    if (restoring.current) return;
                    if (h.scrollOffset === lastOffset.current) return;  // growth under a still scrollTop is not leaving the bottom
                    const before = lastOffset.current;
                    lastOffset.current = h.scrollOffset;
                    const index = h.findItemIndex(h.scrollOffset);
                    const key = rowKeys.current[index];
                    if (key !== undefined) anchor.current = { key, inset: Math.max(0, h.scrollOffset - h.getItemOffset(index)) };
                    // The DOM is the truth: virtua's viewport size lags the scroll event after a viewport resize.
                    // A following list reads the DOM: its content can shrink a lot at once (folded lines), leaving the cached height stale.
                    const far = !atBottom.current && d.sh - d.ch - h.scrollOffset > 400;  // far from the bottom by the cached sizes: no DOM read
                    const el = far ? null : hostRef.current!.querySelector<HTMLElement>(".virtual_list__scroller");
                    const at = far ? false : el ? el.scrollHeight - el.clientHeight - el.scrollTop <= BOTTOM_EPS_PX : h.scrollOffset + h.viewportSize >= h.scrollSize - BOTTOM_EPS_PX;
                    // A downward move that ends short of the bottom is our own follow landing on a row whose size was
                    // still estimated: not the user leaving, keep following.
                    // (also the first event of a fresh list: before = -1)
                    if (!at && atBottom.current && h.scrollOffset > before && !dragging.current) { followEnd(); return; }
                    atBottom.current = at;
                    setStuck(atBottom.current);
                    remember();
                }}
            >
                {(item, index) => <ListRow key={itemKey(item)} rowKey={itemKey(item)} item={item} index={index} className={rowClass} render={renderItem} />}
            </VList>
            </KeepPlaceContext.Provider>
            <RowScrollbar getList={() => listRef.current} count={rows.length} shownRows={shownRows} onEnd={jumpToEnd} onDrag={(on) => { dragging.current = on; }} />
            {!stuck && (
                <Clickable onClick={jumpToEnd}>
                    <button className={withClass("virtual_list__scroll_btn", classNames?.button)}>↓</button>
                </Clickable>
            )}
        </div>
    );
}

// A virtualized list that starts at the bottom and follows new rows while it stays there (virtua has no
// followOutput), with a button back to the bottom. It knows only rows, their keys and how to draw one.
export const VirtualList = React.forwardRef(VirtualListView) as <T>(props: VirtualListProps<T> & React.RefAttributes<VirtualListHandle>) => React.ReactElement;
