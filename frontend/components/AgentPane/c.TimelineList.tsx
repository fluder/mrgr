import React from "react";
import { VList, VListHandle } from "virtua";
import { Clickable } from "@/components/toolkit/Clickable";
import { useFollowLastItem } from "./c.TimelineItem";
import { RowScrollbar } from "./c.RowScrollbar";

const BOTTOM_EPS_PX = 4;
const OVERSCAN_PX = 600;

// Put a virtua list's scroller at its real bottom. scrollToIndex(last, end) rests on the sizes virtua has
// measured so far and lands up to a few hundred px short; the DOM scroll height is the truth. Rows near the bottom
// are measured as they appear and the height changes then: callers repeat this from the size change of the list
// content (ResizeObserver) and from the scroll event it causes, while following is wanted.
export function pinToBottom(scroller: HTMLElement | null | undefined) {
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
}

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

// The rows a list shows while the reader is scrolled up. The server keeps only the newest rows of a chat and drops the
// oldest as new ones arrive, so a row being read would leave the list within seconds (and the view with it). While
// `hold` is set for a list, the rows dropped from its front are kept here and shown in front of the server's rows;
// when the reader is back at the bottom they are released in one step (a real count change, so virtua's `shift` applies
// there, see useShiftOnTrim). Returns the rows to show by list id.
export function useHeldFront<T>(lists: Map<string, { items: T[]; hold: boolean }>, keyOf: (item: T) => string): Map<string, T[]> {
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
        }
        next.set(id, { prev: items.slice(), kept });
        shown.set(id, kept.length ? [...kept, ...items] : items);
    });
    React.useLayoutEffect(() => { state.current = next; });
    return shown;
}

// Where a list was left, kept by the owner (the pane store) in memory per list so a remounted list (member or view
// switch) comes back the same: stuck lists at the bottom, scrolled-up lists at their offset.
// The place of a scrolled-up list is the row at the top of the view and the px offset into it (row sizes are
// estimates until measured, so a plain scroll offset does not come back to the same row).
export type ListAnchor = { index: number; inset: number };
export type ListMemo = { stuck: boolean; anchor: ListAnchor | null };

// Read-only virtualized timeline that starts at the bottom and follows new output while it stays there
// (virtua has no followOutput). Used by the member Chat and Activity views.
export function TimelineList<T>(props: {
    items: T[];
    itemKey: (item: T) => string;
    renderItem: (item: T, index: number) => React.ReactNode;
    testId: string;
    memory?: { memos: Map<string, ListMemo>; key: string };  // where to keep the stuck / offset state across remounts
}) {
    const { itemKey, renderItem, testId, memory } = props;
    const items = props.items.some(it => it == null) ? props.items.filter(it => it != null) : props.items;  // a hole in the list must not take the whole view down
    const memo = React.useRef(memory?.memos.get(memory.key)).current;  // the state at mount
    const restoring = React.useRef(false);
    const listRef = React.useRef<VListHandle>(null);
    const hostRef = React.useRef<HTMLDivElement>(null);
    const atBottom = React.useRef(memo?.stuck ?? true);
    const [stuck, setStuck] = React.useState(atBottom.current);  // atBottom for rendering: shows the scroll-to-bottom button
    const lastOffset = React.useRef(-1);
    const dragging = React.useRef(false);  // the scrollbar thumb is being dragged: its moves are the user's
    const anchor = React.useRef<ListAnchor | null>(memo && !memo.stuck ? memo.anchor : null);  // where the view is / is to be put
    const rows = useHeldFront(new Map([["list", { items, hold: !stuck }]]), itemKey).get("list")!;  // rows the server dropped stay while reading above
    const trim = useShiftOnTrim(new Map([["list", rows.map(itemKey)]])), shift = trim.has("list");
    const listRows = trim.held.has("list") ? rows.slice(0, rows.length - trim.held.get("list")!) : rows;  // rows appended in the trimming render wait one render
    const remember = () => memory?.memos.set(memory.key, { stuck: atBottom.current, anchor: anchor.current });
    const jumpToEnd = () => {
        atBottom.current = true;
        setStuck(true);
        remember();
        scrollToEnd();
    };
    const scrollToEnd = () => { if (atBottom.current) pinToBottom(hostRef.current?.querySelector<HTMLElement>(".agent_pane__timeline")); };

    useFollowLastItem(items.length ? itemKey(items[items.length - 1]) : undefined, () => { if (atBottom.current) scrollToEnd(); });
    // A list that was scrolled up comes back at its anchor row. virtua ignores scroll commands until it has measured
    // rows, so the restore is repeated on the size changes of the list content (see the observer below) until the
    // anchor holds, or the user acts on the list.
    const restoreAnchor = () => {
        const h = listRef.current, a = anchor.current;
        if (!h || !a || !items.length) { restoring.current = false; return; }
        const index = Math.min(a.index, items.length - 1);
        h.scrollToIndex(index, { align: "start", offset: a.inset });
        if (h.findItemIndex(h.scrollOffset) === index && Math.abs(h.scrollOffset - h.getItemOffset(index) - a.inset) <= 2) {
            lastOffset.current = h.scrollOffset;
            restoring.current = false;
        }
    };
    // The button shows exactly when the list is not stuck: a list that ended at the bottom without a scroll event
    // (content shrank) is stuck again; the DOM decides.
    const syncBottom = () => {
        const el = hostRef.current?.querySelector<HTMLElement>(".agent_pane__timeline");
        if (!el || !el.clientHeight || el.scrollHeight - el.clientHeight - el.scrollTop > BOTTOM_EPS_PX) return;
        atBottom.current = true;
        setStuck(true);
        remember();
    };
    // Sizes read in the size-observer paths (layout clean) and used by the scroll path, which runs right after the list
    // library's React update (a layout read there is a forced style / layout). Far from the bottom the cached sizes decide.
    const dims = React.useRef<{ w: number; ch: number; sh: number } | null>(null);
    const refreshDims = () => {
        const el = hostRef.current?.querySelector<HTMLElement>(".agent_pane__timeline");
        if (el && hostRef.current) dims.current = { w: hostRef.current.clientWidth, ch: el.clientHeight, sh: el.scrollHeight };
    };
    const endRestore = () => { restoring.current = false; };
    React.useEffect(() => {
        if (atBottom.current) scrollToEnd();
        else if (anchor.current) { restoring.current = true; restoreAnchor(); }
        const inner = hostRef.current?.querySelector(".agent_pane__timeline > div");
        if (!inner) return;
        refreshDims();
        const ro = new ResizeObserver(() => {
            refreshDims();
            if (atBottom.current) scrollToEnd();
            else if (restoring.current) restoreAnchor();
            else syncBottom();
        });
        ro.observe(inner);
        return () => ro.disconnect();
    }, []);

    // The view stays mounted while hidden and the browser resets the scrollTop of hidden lists: restore it on show.
    React.useEffect(() => {
        const el = hostRef.current;
        if (!el) return;
        let shown = el.clientWidth > 0;
        const ro = new ResizeObserver(() => {
            refreshDims();
            const nowShown = el.clientWidth > 0;
            if (nowShown && !shown) {
                if (atBottom.current) scrollToEnd();
                else if (anchor.current) { restoring.current = true; restoreAnchor(); }
            } else if (restoring.current) restoreAnchor();
            shown = nowShown;
        });
        ro.observe(el);
        return () => ro.disconnect();
    }, []);

    return (
        <div className="agent_pane__timeline_host" data-testid={testId} ref={hostRef}
             onWheel={endRestore} onPointerDown={endRestore} onTouchStart={endRestore} onKeyDown={endRestore}>
            <VList
                ref={listRef}
                className="agent_pane__timeline"
                data={listRows}
                shift={shift}
                bufferSize={OVERSCAN_PX}
                onScroll={() => {
                    const h = listRef.current;
                    // Hidden (width 0; the height stays): the browser resets scrollTop to 0 before any observer sees the hide.
                    if (!dims.current) refreshDims();
                    const d = dims.current;
                    if (!h || !d?.w || restoring.current) return;
                    if (h.scrollOffset === lastOffset.current) return;  // growth under a still scrollTop is not leaving the bottom
                    const before = lastOffset.current;
                    lastOffset.current = h.scrollOffset;
                    const index = h.findItemIndex(h.scrollOffset);
                    anchor.current = { index, inset: Math.max(0, h.scrollOffset - h.getItemOffset(index)) };
                    // The DOM is the truth: virtua's viewport size lags the scroll event after a viewport resize.
                    const far = d.sh - d.ch - h.scrollOffset > 400;  // far from the bottom by the cached sizes: no DOM read
                    const el = far ? null : hostRef.current!.querySelector<HTMLElement>(".agent_pane__timeline");
                    const at = far ? false : el ? el.scrollHeight - el.clientHeight - el.scrollTop <= BOTTOM_EPS_PX : h.scrollOffset + h.viewportSize >= h.scrollSize - BOTTOM_EPS_PX;
                    // A downward move that ends short of the bottom is our own follow landing on a row whose size was
                    // still estimated: not the user leaving, keep following.
                    // (also the first event of a fresh list: before = -1)
                    if (!at && atBottom.current && h.scrollOffset > before && !dragging.current) { scrollToEnd(); return; }
                    atBottom.current = at;
                    setStuck(atBottom.current);
                    remember();
                }}
            >
                {(item, index) => <div key={itemKey(item)} data-key={itemKey(item)} className="agent_pane__timeline_row">{renderItem(item, index)}</div>}
            </VList>
            <RowScrollbar getList={() => listRef.current} count={rows.length} onEnd={jumpToEnd} onDrag={(on) => { dragging.current = on; }} />
            {!stuck && (
                <Clickable onClick={jumpToEnd}>
                    <button className="agent_pane__scroll_btn">↓</button>
                </Clickable>
            )}
        </div>
    );
}
