import { Icon } from "@/components/toolkit/Icon";
import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { VList, VListHandle } from "virtua";
import { useKeyboardOverlap } from "@/components/toolkit/VirtualKeyboard/overlay";
import { container } from "@/utils/mobx";
import { useSwipe } from "@/utils/swipe";
import { TextInput } from "@/components/toolkit/TextInput";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { Clickable } from "@/components/toolkit/Clickable";
import { TabList, TAB_ACTIVE_ATTR, TAB_STICKY_END_ATTR } from "@/components/toolkit/Tabs/c.TabList";
import { Split, SplitPane } from "@/components/toolkit/Split";
import { AgentPaneStore, TEAM_LIST_MIN_PX } from "./store";
import { TimelineItem } from "./c.TimelineItem";
import { forgetItemOpen } from "./c.ItemOpen";
import { RowScrollbar, pinToBottom, useFollowLastItem, useHeldFront, useShiftOnTrim } from "@/components/toolkit/VirtualList";
import { SelectionMenu } from "./c.SelectionMenu";
import { PromptBanners } from "./c.PromptBanners";
import { SessionControls } from "./c.SessionControls";
import { ActivityRing } from "./c.ActivityRing";
import { MemberTabMark } from "./team/c.MemberState";
import { TeamSidebar } from "./team/TeamSidebar";
import { MemberView } from "./team/MemberView";
import { ProjectTeamDialog } from "./team/ProjectTeamDialog";
import { TeamUsage } from "./team/TeamUsage";
import { AttachButton, DraftChips, useFileDrop } from "./attachments";
import { PromptEventStore } from "@/app_store/agent/PromptEvent.generated";
import { appStore } from "@/app_store";
import { ContextUsage } from "./c.ContextUsage";
import { ContextChips } from "./c.ContextChips";
import { WaitingMessages } from "./c.WaitingMessages";
import { RowMenu } from "@/components/TeamSettings/c.RowMenu";
import { t } from "@/i18n";

// A tab's title: the session's name, else the first words of its first prompt, else "session".
function tabTitle(session: { name: string | null; first_prompt: string | null } | null): string {
    return session?.name?.trim() || session?.first_prompt?.trim().replace(/\s+/g, " ") || "session";
}

function tabLabel(session: { name: string | null; first_prompt: string | null } | null): string {
    const full = tabTitle(session);
    if (full.length <= 24) return full;
    const cut = full.slice(0, 24);
    const space = cut.lastIndexOf(" ");
    return (space > 10 ? cut.slice(0, space) : cut) + "…";
}
import "./s.agent_pane.css";
import "./s.quote_bar.css";


// Render extra px of timeline rows above/below the viewport so scrolling
// through history stays smooth instead of flashing blank. Smaller than the
// deployment log buffer since chat items (markdown/widgets) are heavier.
const TIMELINE_OVERSCAN_PX = 600;
const BOTTOM_EPS_PX = 4;
// Prompt textarea grows with its content up to this height, then scrolls.
// Max height of the prompt field at 100% UI scale.
const PROMPT_MAX_HEIGHT_PX = 200;
const PROMPT_BANNER_PX = 34;  // height of a prompt banner (padding + one line + border)
const BANNER_SLACK_PX = 4;  // a prompt scrolled to just below the banner (to the pixel) counts as in view, not under it

// Runs once when it mounts. Placed next to a list to notice that the list was mounted anew: virtua hands out
// a new handle object whenever it re-renders, so the handle cannot tell a remount from a re-render.
const OnMount = (props: { run: () => void }) => {
    useEffect(() => { props.run(); }, []);
    return null;
};

export const AgentPane = container((props: {
    store: AgentPaneStore;
}) => {
    const store = props.store;
    const virtuosoRefs = useRef<Map<string, VListHandle>>(new Map());
    const inputAreaRef = useRef<HTMLDivElement>(null);
    const timelineStripRef = useRef<HTMLDivElement>(null);
    useKeyboardOverlap(timelineStripRef);  // the list ends above the on-screen keyboard
    const [expandedItems, setExpandedItems] = useState<Map<string, Set<string>>>(new Map());  // event ids: rows shift when the oldest drops out

    // Rows dropped from the front of a capped history: virtua keeps the scroll position (`shift`) and the saved
    // position, a row index, moves with the rows.
    // A tab scrolled up (saved position set) keeps the rows the server drops until it is back at the bottom.
    const shownRows = useHeldFront(
        new Map(store.allTabs.map(tab => [tab.id, { items: tab.session?.flat_history ?? [], hold: store.tabSettingsFor(tab.id).position !== null }])),
        it => it?.event_id);
    const shifted = useShiftOnTrim(
        new Map<string, string[]>(store.allTabs.map(tab => [tab.id, (shownRows.get(tab.id) ?? []).map(it => it?.event_id)] as [string, string[]])),
        (tabId, removed, removedKeys) => {
            forgetItemOpen(removedKeys);
            const pos = store.tabSettingsFor(tabId).position;
            if (pos !== null) {
                if (pos - removed < 0) store.scrollInsets.delete(tabId);  // the saved row itself was dropped: its inset goes with it
                store.changePosition(Math.max(0, pos - removed), tabId);
            }
        });

    const toggleExpanded = useCallback((sessionId: string, eventId: string) => {
        setExpandedItems(prev => {
            const next = new Map(prev);
            const set = new Set(prev.get(sessionId) ?? []);
            if (set.has(eventId)) set.delete(eventId);
            else set.add(eventId);
            next.set(sessionId, set);
            return next;
        });
    }, []);

    const initializedTabs = useRef<Set<string>>(new Set());
    const placedTabs = useRef<Set<string>>(new Set());  // initial scroll done: only then do scroll events mean the user moved
    const lastOffsets = useRef<Map<string, number>>(new Map());
    const lastHeights = useRef<Map<string, number>>(new Map());
    const lastIndexOf = (tabId: string) => (store.allTabs.find(tb => tb.id === tabId)?.session?.flat_history.length ?? 0) - 1;

    // virtua reports the truly visible range (no overscan), so no DOM walking is needed.
    // The visible range (what the prompt banner is derived from) is read from the DOM scroller, on scroll events and on
    // every size change of the list (content, viewport, pane), so it never lags new rows or a resize.
    // Sizes of a tab's list, read in the size-observer paths (layout is clean there) and used by the scroll path, which
    // runs right after the list library's React update: a layout read there is a forced style / layout.
    // Far from the bottom the cached sizes decide; near the bottom (where a stale size after a resize matters) the DOM does.
    const dims = useRef<Map<string, { w: number; ch: number; sh: number }>>(new Map());
    const STALE_GAP_PX = 400;
    const refreshDims = (tabId: string) => {
        const el = timelineEl(tabId);
        if (el) dims.current.set(tabId, { w: timelineStripRef.current?.clientWidth ?? 0, ch: el.clientHeight, sh: el.scrollHeight });
    };
    const updateRange = (tabId: string, cached = false): number => {
        const h = virtuosoRefs.current.get(tabId), el = timelineEl(tabId);
        if (!h || !el) return -1;
        if (!cached || !dims.current.has(tabId)) refreshDims(tabId);
        const d = dims.current.get(tabId)!;
        if (!d.w) return -1;
        const top = cached ? h.scrollOffset : el.scrollTop;
        const start = h.findItemIndex(top), end = h.findItemIndex(top + d.ch);
        // the prompt banners overlay the first / last strip of the view: rows under them do not count as in view
        const bannerStart = h.findItemIndex(top + PROMPT_BANNER_PX - BANNER_SLACK_PX), bannerEnd = h.findItemIndex(top + d.ch - PROMPT_BANNER_PX + BANNER_SLACK_PX);
        const prev = store.sessionRanges.get(tabId);
        if (prev?.startIndex !== start || prev?.endIndex !== end || prev?.bannerStart !== bannerStart || prev?.bannerEnd !== bannerEnd) {
            store.changeRenderedRange({ startIndex: start, endIndex: end, bannerStart, bannerEnd }, tabId);
        }
        return start;
    };
    const onTimelineScroll = (tabId: string) => {
        const h = virtuosoRefs.current.get(tabId);
        if (!dims.current.has(tabId)) refreshDims(tabId);
        const d = dims.current.get(tabId);
        if (placing.current.has(tabId) && d?.w) { continuePlacing(tabId); return; }
        // Hidden pane (width 0; the height stays): the browser resets scrollTop to 0 before any observer sees the hide.
        if (!h || !d?.w) return;
        const start = updateRange(tabId, true);
        const far = d.sh - d.ch - h.scrollOffset > STALE_GAP_PX;  // far from the bottom by the cached sizes: no DOM read needed
        if (tabId !== store.activeTabId || !placedTabs.current.has(tabId)) return;
        // Stuck to the bottom, and the user has not touched the list since it was last at the bottom: a scroll that leaves
        // the bottom is the list compensating for a size change (rows measured or unmounted above the view), not the
        // user: follow it back.
        const tail = timelineEl(tabId);
        if (tail) {
            const gap = far ? d.sh - d.ch - h.scrollOffset : tail.scrollHeight - tail.clientHeight - tail.scrollTop;
            if (gap > BOTTOM_EPS_PX && store.isAtBottom && !userSinceBottom.current.has(tabId)) { pinToBottom(tail); return; }
        }
        if (!userMoved.current.has(tabId)) return;
        // content growing under a stationary scrollTop (streaming) is not the user leaving the bottom
        const offset = h.scrollOffset, before = lastOffsets.current.get(tabId), moved = offset !== before;
        lastOffsets.current.set(tabId, offset);
        if (!moved) return;
        // The DOM is the truth for the bottom: virtua's viewport size is updated by its own observer after the scroll
        // event, so after the viewport shrank or grew (input area) its size is stale and the list looked above the bottom.
        const el = timelineEl(tabId);
        const atBottom = far ? false : el ? el.scrollHeight - el.clientHeight - el.scrollTop <= BOTTOM_EPS_PX : offset + h.viewportSize >= h.scrollSize - BOTTOM_EPS_PX;
        const wasAtBottom = store.isAtBottom;
        // Leaving the bottom is scrolling UP. A downward move that ends short of the bottom is our own follow
        // landing on a row whose size was still estimated: not the user, keep following.
        // (also a move up that comes with the content getting shorter: rows re-measured / removed, the list compensating)
        const height = far ? d.sh : el?.scrollHeight ?? 0, shrunk = height < (lastHeights.current.get(tabId) ?? height);
        lastHeights.current.set(tabId, height);
        if (!atBottom && store.isAtBottom && before !== undefined && (offset > before || shrunk) && !draggingTabs.current.has(tabId)) { scrollToBottom(); return; }
        // away from the bottom keep the saved place current, so a tab switch restores where the user is now
        const wanted = atBottom ? null : start;
        if (atBottom) store.scrollInsets.delete(tabId);
        else store.scrollInsets.set(tabId, Math.max(0, offset - h.getItemOffset(start)));
        if (wanted !== store.position) store.changePosition(wanted);
        // arriving at the bottom from far above (scrollbar drag, End): rows there are measured only now and the
        // height grows under the stationary scrollTop, so finish the landing and keep following
        if (atBottom && !wasAtBottom && !(before !== undefined && offset < before)) scrollToBottom();  // an upward move (the user's animation under way) is not an arrival
    };

    const getActiveVirtuoso = () =>
        store.activeTabId ? virtuosoRefs.current.get(store.activeTabId) ?? null : null;

    // Walk through the prompts: the chosen prompt goes to the top of the view, just below the top banner (the banner of the
    // prompt before it takes that place, so the prompt itself stays readable).
    const goToPrompt = (index: number) => {
        getActiveVirtuoso()?.scrollToIndex(index, { smooth: true, align: "start", offset: -PROMPT_BANNER_PX });
    };

    const timelineEl = (tabId: string) =>
        timelineStripRef.current?.querySelector<HTMLElement>(`[data-tab-id="${tabId}"] .agent_pane__timeline`);

    // Real bottom of the DOM scroller (see pinToBottom); repeated by the content size observer below while following.
    const scrollToBottom = () => {
        store.changePosition(null);
        const tabId = store.activeTabId;
        if (tabId && store.isAtBottom) pinTab(tabId);
    };

    // Sending goes to the bottom and sticks, from wherever the list was; the follow below does the rest.
    const sendPrompt = () => {
        if (store.canSendPrompt && store.isConnected) scrollToBottom();
        store.sendPrompt();
    };

    useFollowLastItem(store.activeTabId ?? undefined, store.lastEventId, shownRows.get(store.activeTabId ?? "")?.length ?? 0, () => { if (store.isAtBottom) scrollToBottom(); });

    // Scroll a tab to its saved position (or the bottom).
    // virtua ignores scroll commands until it has measured something and sizes keep changing while it measures.
    // So a tab stays "placing" (scroll events are not the user's yet) and the placement is repeated on every
    // real signal: the list content or viewport changing size, or the scroll our own placement caused. It is
    // done once the target holds and the total size did not change since the previous run, or when the user
    // acts on the list (wheel, touch, pointer, key).
    // The target is read from the store on every run (a trim of the history moves it), and clamped to the list.
    // Placing also ends when the target cannot be reached: the list sits at its end, or the scroll command left
    // the offset where it was.
    const placing = useRef<Map<string, { stableSize: number; rowSize?: number }>>(new Map());
    const continuePlacing = (tabId: string) => {
        const st = placing.current.get(tabId);
        if (!st) return;
        const list = virtuosoRefs.current.get(tabId);
        if (!list) { placing.current.delete(tabId); return; }
        const saved = store.tabSettingsFor(tabId).position;
        const pos = saved === null ? null : Math.min(saved, lastIndexOf(tabId));
        const offsetBefore = list.scrollOffset;
        let deferred = false;
        if (pos === null || pos < 0) {
            const el = timelineEl(tabId);
            if (el) el.scrollTop = el.scrollHeight;
        } else {
            // The inset is a distance inside the saved row. While the row is still an estimate (smaller than the inset, and
            // its size changed since the last run) land on its start: it gets measured there, which re-runs this.
            const inset = pos === saved ? store.scrollInsets.get(tabId) ?? 0 : 0, rendered = timelineEl(tabId)?.querySelector<HTMLElement>(`[data-item-index="${pos}"]`)?.closest<HTMLElement>(".agent_pane__timeline_row"), size = rendered?.offsetHeight ?? list.getItemSize(pos);  // the rendered row is the measured truth
            deferred = inset > size && (!rendered || size !== st.rowSize);
            st.rowSize = size;
            list.scrollToIndex(pos, { align: "start", offset: deferred ? 0 : Math.min(inset, Math.max(0, size - 1)) });
        }
        const atEnd = list.scrollOffset + list.viewportSize >= list.scrollSize - BOTTOM_EPS_PX;
        const atTarget = pos === null || pos < 0 ? atEnd : list.findItemIndex(list.scrollOffset) === pos;
        const unreachable = atEnd || list.scrollOffset === offsetBefore;
        const settled = !deferred && (atTarget || unreachable) && list.scrollSize === st.stableSize;
        st.stableSize = list.scrollSize;
        if (settled) endPlacing(tabId);
    };
    // The scroll-to-bottom button shows exactly when the tab is not stuck, so a list that ended at the bottom without
    // a scroll event (content shrank, pane resized, placement done) is stuck again; the DOM decides, as in onTimelineScroll.
    const syncBottom = (tabId: string) => {
        if (tabId !== store.activeTabId || store.isAtBottom || placing.current.has(tabId) || !userMoved.current.has(tabId)) return;
        const el = timelineEl(tabId);
        if (el && el.scrollHeight - el.clientHeight - el.scrollTop <= BOTTOM_EPS_PX) store.changePosition(null, tabId);
    };
    // A tab's saved place (row, stick) is only rewritten after the user acted on that tab since it was placed: a restored
    // list that lands at the bottom while rows are still estimated, or drifts while rows are measured, must not
    // overwrite the saved row (it would be lost on the next reload).
    const userMoved = useRef<Set<string>>(new Set());
    const draggingTabs = useRef<Set<string>>(new Set());  // the scrollbar thumb is being dragged: its moves are the user's, never our own follow landing
    const userSinceBottom = useRef<Set<string>>(new Set());  // the user acted on the tab since our last pin to the bottom
    // Our own pin to the bottom: from here the list is 'at the bottom' again for the follow rule above.
    const pinTab = (tabId: string) => { userSinceBottom.current.delete(tabId); pinToBottom(timelineEl(tabId)); };
    // An input with upward intent while stuck leaves the bottom at the input event itself: no pin of ours (size observers
    // while following) can then swallow the rest of a smooth wheel / key scroll as 'compensation'.
    const leaveBottom = (tabId: string) => {
        if (tabId !== store.activeTabId || !store.isAtBottom) return;
        const h = virtuosoRefs.current.get(tabId);
        store.changePosition(h ? h.findItemIndex(h.scrollOffset) : 0);
    };
    const touchY = useRef(0);
    const userActed = (tabId: string) => { userMoved.current.add(tabId); userSinceBottom.current.add(tabId); endPlacing(tabId); };
    // Browser find-in-page scrolls the list without any input event reaching it: the find shortcut counts as the user acting.
    useEffect(() => {
        const onFind = (e: KeyboardEvent) => {
            const find = ((e.ctrlKey || e.metaKey) && (e.key === "f" || e.key === "g")) || e.key === "F3";
            if (find && store.activeTabId) userActed(store.activeTabId);
        };
        document.addEventListener("keydown", onFind, true);
        return () => document.removeEventListener("keydown", onFind, true);
    }, []);
    const endPlacing = (tabId: string) => {
        if (!placing.current.delete(tabId)) return;
        placedTabs.current.add(tabId);
        syncBottom(tabId);
    };
    const placeTab = (tabId: string) => {
        userMoved.current.delete(tabId);
        placedTabs.current.delete(tabId);
        lastOffsets.current.set(tabId, -1);  // a placed list is fresh: the offset kept from before the list was remounted is not the user's
        placing.current.set(tabId, { stableSize: -1 });
        continuePlacing(tabId);
    };

    // What placing waits for: size changes of the list content and of the scroller (re-observed after every
    // render because the elements get replaced; observing the same element again is a no-op).
    const placeObserver = useRef<ResizeObserver | null>(null);
    if (!placeObserver.current) {
        placeObserver.current = new ResizeObserver(entries => entries.forEach(entry => {
            const tabId = (entry.target as HTMLElement).closest<HTMLElement>("[data-tab-id]")?.dataset.tabId;
            if (!tabId) return;
            refreshDims(tabId);
            if (!dims.current.get(tabId)?.w) return;
            if (placing.current.has(tabId)) continuePlacing(tabId);
            else if (store.isAtBottom && tabId === store.activeTabId) pinTab(tabId);  // following: rows were measured
            else syncBottom(tabId);
            if (tabId === store.activeTabId) updateRange(tabId);
        }));
    }
    useEffect(() => {
        timelineStripRef.current?.querySelectorAll(".agent_pane__timeline, .agent_pane__timeline > div")
            .forEach(el => placeObserver.current!.observe(el));
    });
    useEffect(() => () => placeObserver.current?.disconnect(), []);
    // A closed tab leaves no per-tab state behind (refs here, the pane store's maps, the open state of its rows).
    const knownTabs = useRef<Map<string, { id: string; session: { flat_history: Array<{ event_id: string }> } | null }>>(new Map());
    useEffect(() => {
        store.allTabs.forEach(tb => knownTabs.current.set(tb.id, tb));
        knownTabs.current.forEach((tb, id) => {
            if (store.allTabs.some(t => t.id === id)) return;
            knownTabs.current.delete(id);
            forgetItemOpen((tb.session?.flat_history ?? []).map(it => it.event_id));
            [placing, userMoved, userSinceBottom, draggingTabs, dims, lastOffsets, lastHeights, placedTabs, initializedTabs, virtuosoRefs]
                .forEach(r => { const c = r.current as unknown as { delete(k: string): unknown }; c.delete(id); });
            store.scrollInsets.delete(id);
            store.sessionRanges.delete(id);
        });
    }, [store.allTabs.length]);

    // Each time a tab gets its history, place it. Runs on initial mount and whenever allTabs grows or a history loads.
    useEffect(() => {
        store.allTabs.forEach(tab => {
            if (initializedTabs.current.has(tab.id)) return;
            if (lastIndexOf(tab.id) < 0) return;  // history not loaded yet: nothing to scroll to
            initializedTabs.current.add(tab.id);
            placeTab(tab.id);
        });
    }, [store.allTabs.length, store.allTabs.filter(tb => (tb.session?.flat_history.length ?? 0) > 0).length]);

    // The pane stays mounted while hidden (other section open); the browser resets the scrollTop of hidden lists,
    // so put a tab back when its wrap becomes visible again. The wraps are observed after every render because
    // their elements get replaced.
    const shownWraps = useRef(new WeakMap<Element, boolean>());
    const wrapObserver = useRef<ResizeObserver | null>(null);
    if (!wrapObserver.current) {
        wrapObserver.current = new ResizeObserver(entries => entries.forEach(entry => {
            const nowShown = entry.contentRect.width > 0, wasShown = shownWraps.current.get(entry.target);
            shownWraps.current.set(entry.target, nowShown);
            const tabId = (entry.target as HTMLElement).dataset.tabId;
            if (tabId) refreshDims(tabId);
            if (nowShown && wasShown === false && tabId && initializedTabs.current.has(tabId)) placeTab(tabId);
        }));
    }
    useEffect(() => {
        timelineStripRef.current?.querySelectorAll(".agent_pane__timeline_wrap").forEach(el => {
            if (!shownWraps.current.has(el)) shownWraps.current.set(el, el.clientWidth > 0);
            wrapObserver.current!.observe(el);
        });
    });
    useEffect(() => () => wrapObserver.current?.disconnect(), []);

    // When input area or timeline strip resizes, keep scroll pinned to bottom.
    useEffect(() => {
        const els = [inputAreaRef.current, timelineStripRef.current].filter(Boolean) as HTMLElement[];
        if (!els.length) return;
        const ro = new ResizeObserver(() => {
            if (store.activeTabId) refreshDims(store.activeTabId);
            if (store.isAtBottom) scrollToBottom();
            else if (store.activeTabId) syncBottom(store.activeTabId);
            if (store.activeTabId) updateRange(store.activeTabId);
        });
        els.forEach(el => ro.observe(el));
        return () => ro.disconnect();
    }, []);

    // virtua has no followOutput: pin to bottom when the content grows (streaming, expanding rows).
    useEffect(() => {
        const inner = timelineStripRef.current?.querySelectorAll<HTMLElement>(".agent_pane__timeline > div") ?? [];
        if (!inner.length) return;
        const ro = new ResizeObserver(() => { if (store.isAtBottom) scrollToBottom(); });
        inner.forEach(el => ro.observe(el));
        return () => ro.disconnect();
    }, [store.allTabs.length]);

    // Grow the prompt textarea only when its content overflows the single-line height.
    const fitPromptHeight = useCallback(() => {
        const el = inputAreaRef.current?.querySelector("textarea");
        if (!el) return;
        el.style.height = "";
        el.style.overflowY = "";
        const border = el.offsetHeight - el.clientHeight;
        const needed = el.scrollHeight + border;
        if (needed <= el.offsetHeight) return;
        const maxHeight = PROMPT_MAX_HEIGHT_PX * appStore.settings.fontFactor;
        el.style.height = `${Math.min(needed, maxHeight)}px`;
        el.style.overflowY = needed > maxHeight ? "auto" : "hidden";
    }, []);

    useLayoutEffect(fitPromptHeight, [store.prompt]);

    // Width changes (pane resize) change wrapping, so re-fit.
    useEffect(() => {
        const el = inputAreaRef.current?.querySelector("textarea");
        if (!el) return;
        let width = el.clientWidth;
        const ro = new ResizeObserver(() => {
            if (el.clientWidth === width) return;
            width = el.clientWidth;
            fitPromptHeight();
        });
        ro.observe(el);
        return () => ro.disconnect();
    }, []);

    // A quote put into the prompt: focus it, cursor after the quote.
    useLayoutEffect(() => {
        const request = store.promptCursorRequest;
        const el = inputAreaRef.current?.querySelector("textarea");
        if (!request || !el) return;
        el.focus();
        el.setSelectionRange(request.pos, request.pos);
        el.scrollTop = el.scrollHeight;
    }, [store.promptCursorRequest]);

    // Focus the prompt input when a new session is created.
    useEffect(() => {
        if (store.sessionCreatedCount === 0) return;
        const el = inputAreaRef.current?.querySelector("textarea");
        el?.focus();
    }, [store.sessionCreatedCount]);

    const swipeNav = useRef(false);
    const swipeHandlers = useSwipe(
        () => {
            const tabs = store.allTabs;
            const idx = tabs.findIndex(t => t.id === store.activeTabId);
            if (idx < tabs.length - 1) { swipeNav.current = true; store.selectClaudeSession(tabs[idx + 1].id); }
        },
        () => {
            const tabs = store.allTabs;
            const idx = tabs.findIndex(t => t.id === store.activeTabId);
            if (idx > 0) { swipeNav.current = true; store.selectClaudeSession(tabs[idx - 1].id); }
        },
    );

    const draft = store.activeTabId && !store.activeMemberId ? store.attachments(store.activeTabId) : null;
    const fileDrop = useFileDrop(draft);

    const activeIdx = store.allTabs.findIndex(t => t.id === store.activeTabId);

    const activeMember = store.activeMember;
    const memberTabActive = store.activeMemberId !== null;
    const layoutRef = useRef<HTMLDivElement>(null);
    useEffect(() => {
        const el = layoutRef.current;
        if (!el) return;
        const ro = new ResizeObserver(() => store.setLayoutWidth(el.clientWidth));
        ro.observe(el);
        return () => ro.disconnect();
    }, []);

    const pane = (
        <div className="agent_pane" {...(memberTabActive ? {} : swipeHandlers)}
             onPointerDownCapture={() => store.closeTeamListOnPaneClick()}>
            <TabList className="agent_pane__tabs" activeKey={store.activeMemberId ?? store.activeTabId}>
                {store.teamAvailable && (
                    <Clickable onClick={() => store.toggleTeamList()}>
                        <button className={`agent_pane__team_toggle${store.teamListOpen ? " agent_pane__team_toggle--hidden" : ""}`} title={t("team_expand")} data-testid="team-toggle">
                            <Icon name="users" />{store.totalUnread > 0 && <span className="agent_pane__team_unread">{store.totalUnread}</span>}
                        </button>
                    </Clickable>
                )}
                {store.memberTabs.map(m => (
                    <Clickable key={`member-${m.member_id}`} onClick={() => store.openMemberTab(m.member_id)}>
                        <div className={`agent_pane__tab agent_pane__tab--member${store.activeMemberId === m.member_id ? " agent_pane__tab--active" : ""}`}
                             data-testid={`member-tab-${m.name}`}
                             {...(store.activeMemberId === m.member_id ? { [TAB_ACTIVE_ATTR]: "" } : {})}>
                            <MemberTabMark member={m} doerTask={store.runningDoerTask(m.member_id)} />
                            <span className="agent_pane__tab_label">{m.name}</span>
                            {m.unread > 0 && <span className="agent_pane__team_unread">{m.unread}</span>}
                            <Clickable stopPropagation onClick={() => store.closeMemberTab(m.member_id)}>
                                <button className="agent_pane__tab_close" title={t("team_close_tab")}>×</button>
                            </Clickable>
                        </div>
                    </Clickable>
                ))}
                {store.memberTabs.length > 0 && <span className="agent_pane__tab_separator" />}
                {store.allTabs.map(tab => (
                    <Clickable key={tab.id} onClick={() => { swipeNav.current = false; store.selectClaudeSession(tab.id); }}>
                        <div className={`agent_pane__tab${store.activeTabId === tab.id ? " agent_pane__tab--active" : ""}`}
                             {...(!store.activeMemberId && store.activeTabId === tab.id ? { [TAB_ACTIVE_ATTR]: "" } : {})}>
                            <ActivityRing session={tab.session} />
                            <span className="agent_pane__tab_label" title={tabTitle(tab.session)}>{tabLabel(tab.session)}</span>
                            <Clickable stopPropagation onClick={() => store.changeConfirmCloseId(tab.id)}>
                                <button
                                    className="agent_pane__tab_close"
                                    title={t("agent_close_session")}
                                >×</button>
                            </Clickable>
                        </div>
                    </Clickable>
                ))}
                <Clickable onClick={() => store.createClaudeSession()}>
                    <button
                        className="agent_pane__tab_new"
                        {...{ [TAB_STICKY_END_ATTR]: "" }}
                        disabled={!store.canCreateSession}
                        title={t("agent_new_session")}
                    >+</button>
                </Clickable>
            </TabList>

            {memberTabActive ? (
                activeMember ? <MemberView key={activeMember.member_id} store={store} member={activeMember} />
                    : <div className="agent_pane__empty">{t("team_member_gone")}</div>
            ) : store.activeTabId ? (
                <>
                    <div className="agent_pane__timeline_strip_outer" ref={timelineStripRef}>
                        <div
                            className="agent_pane__timeline_strip"
                            data-animated={swipeNav.current || undefined}
                            style={{ transform: `translateX(${-activeIdx * 100}%)` }}
                        >
                            {store.allTabs.map((tab) => {
                                const isActive = tab.id === store.activeTabId;
                                const sessionItems = shownRows.get(tab.id) ?? [];
                                const sessionExpanded = expandedItems.get(tab.id) ?? new Set<string>();

                                const backend = store.tabSettingsFor(tab.id).backend;
                                const renderItem = (index: number, item: PromptEventStore) => (
                                    <TimelineItem
                                        index={index}
                                        item={item}
                                        isExpanded={sessionExpanded.has(item.event_id)}
                                        toggleExpanded={() => toggleExpanded(tab.id, item.event_id)}
                                        onOpenInCode={(path) => store.openFileInCode(path)}
                                        onOpenInReview={(path) => store.openFileInReview(path)}
                                        onLogin={backend ? () => { const current = store.tabSettingsFor(tab.id).backend; if (current) appStore.state.requestAgentLogin(current); } : undefined}
                                    />
                                );

                                return (
                                    <div
                                        key={tab.id}
                                        className="agent_pane__timeline_wrap"
                                        data-tab-id={tab.id}
                                        onWheel={(e) => { userActed(tab.id); if (e.deltaY < 0) leaveBottom(tab.id); }}
                                        onPointerDown={() => userActed(tab.id)}
                                        onTouchStart={(e) => { touchY.current = e.touches[0]?.clientY ?? 0; userActed(tab.id); }}
                                        onTouchMove={(e) => { const y = e.touches[0]?.clientY ?? 0; if (y > touchY.current) leaveBottom(tab.id); touchY.current = y; }}
                                        onKeyDown={(e) => { userActed(tab.id); if (e.key === "PageUp" || e.key === "ArrowUp" || e.key === "Home") leaveBottom(tab.id); }}
                                    >
                                        {isActive && <PromptBanners store={store} onGo={goToPrompt} />}
                                        <OnMount run={() => { if (initializedTabs.current.has(tab.id)) placeTab(tab.id); }} />{/* remounted list: starts at the top */}
                                        <VList
                                            ref={(handle) => {
                                                if (!handle) { virtuosoRefs.current.delete(tab.id); return; }
                                                virtuosoRefs.current.set(tab.id, handle);
                                            }}
                                            className="virtual_list__scroller agent_pane__timeline"
                                            data={shifted.held.has(tab.id) ? sessionItems.slice(0, sessionItems.length - shifted.held.get(tab.id)!) : sessionItems}
                                            shift={shifted.has(tab.id)}
                                            bufferSize={TIMELINE_OVERSCAN_PX}
                                            onScroll={() => onTimelineScroll(tab.id)}
                                        >
                                            {(item, index) => <div key={item.event_id} data-key={item.event_id} className="virtual_list__row agent_pane__timeline_row">{renderItem(index, item)}</div>}
                                        </VList>
                                        <RowScrollbar getList={() => virtuosoRefs.current.get(tab.id) ?? null} count={sessionItems.length} onEnd={scrollToBottom} onDrag={(on) => { if (on) draggingTabs.current.add(tab.id); else draggingTabs.current.delete(tab.id); }} />
                                        {isActive && <WaitingMessages session={store.activeSession} />}
                                        {isActive && !store.isAtBottom && (
                                            <Clickable onClick={scrollToBottom}>
                                                <button className="virtual_list__scroll_btn agent_pane__scroll_btn">↓</button>
                                            </Clickable>
                                        )}
                                    </div>
                                );
                            })}
                        </div>
                    </div>
                    <div className={`agent_pane__input_area${fileDrop.dragging ? " agent_pane__input_area--drop_target" : ""}`}
                         ref={inputAreaRef} {...fileDrop.handlers}>
                        <div className="agent_pane__controls" data-testid="agent-controls" data-streaming={store.isStreaming ? "true" : "false"}>
                            <SessionControls store={store} />
                            <Clickable onClick={() => store.toggleReadonlyMode()}>
                                <button
                                    className={`agent_pane__toggle_btn${store.readonlyMode ? " agent_pane__toggle_btn--active" : ""}`}
                                    title={t("agent_readonly_toggle")}
                                    disabled={store.settingsLocked}
                                >⊘</button>
                            </Clickable>
                            <span className="member_view__spacer" />
                            {store.loginBackend && (
                                <Clickable onClick={() => appStore.state.requestAgentLogin(store.loginBackend!)}>
                                    <button
                                        className="agent_pane__login_link agent_pane__login_link--controls"
                                        title={store.activeSession?.options_error ?? undefined}
                                    >{t("agents_settings_authenticate")}</button>
                                </Clickable>
                            )}
                            <ContextUsage session={store.activeSession} />
                            <RowMenu
                                testId="agent-actions"
                                items={[{ title: "■ " + t("agent_stop"), value: "stop", isDisabled: !store.isStreaming }]}
                                onSelect={() => store.interruptClaudeSession()}
                            />
                        </div>
                        <ContextChips />
                        {draft && <DraftChips draft={draft} />}
                        <SelectionMenu getRoot={() => timelineStripRef.current} onQuote={(text) => store.quoteSelection(text)} />
                        <div className="agent_pane__input_row">
                            {draft && <AttachButton draft={draft} />}
                            <TextInput
                                value={store.prompt}
                                isTextArea
                                submitOnEnter
                                placeholder={t("agent_placeholder")}
                                onChange={(v) => store.changePrompt(v)}
                                onEnter={sendPrompt}
                                onValueRendered={fitPromptHeight}
                            />
                            <Clickable onClick={sendPrompt}>
                                <button
                                    className="agent_pane__send_btn"
                                    disabled={!store.canSendPrompt}
                                >
                                    {t("agent_send")}
                                </button>
                            </Clickable>
                        </div>
                    </div>
                </>
            ) : (
                <div className="agent_pane__empty">
                    <Clickable onClick={() => store.createClaudeSession()}>
                        <button
                            className="agent_pane__empty_btn"
                            disabled={!store.canCreateSession}
                        >
                            {t("agent_new_session")}
                        </button>
                    </Clickable>
                </div>
            )}
            {store.confirmCloseId && (
                <ConfirmDialog
                    title={t("agent_close_session")}
                    message={t("agent_close_session_confirm")}
                    confirmLabel={t("agent_close_session")}
                    danger
                    onConfirm={() => { store.closeClaudeSession(store.confirmCloseId!); store.changeConfirmCloseId(null); }}
                    onCancel={() => store.changeConfirmCloseId(null)}
                />
            )}
        </div>
    );

    // Wide layout: the team list sits beside the chat in a split, resizable while open. Closed, its
    // pane shrinks to 0 (the split stays, so the chat isn't remounted). Narrow: the list overlays the chat.
    const teamSplit = store.teamAvailable && !store.narrowLayout;
    const teamOpen = store.teamListOpen;

    return (
        <div className={`agent_pane_layout${store.narrowLayout ? " agent_pane_layout--narrow" : ""}`} ref={layoutRef}>
        {teamSplit ? (
            <Split
                split="vertical"
                className={`agent_pane_layout__split${teamOpen ? "" : " agent_pane_layout__split--closed"}`}
                allowResize={teamOpen}
                sizes={[teamOpen ? store.teamListWidth : 0]}
                onChange={(sizes: number[]) => { if (teamOpen) store.setTeamListWidth(sizes[0]); }}
                onDragEnd={() => store.commitTeamListWidth()}
            >
                <SplitPane minSize={teamOpen ? TEAM_LIST_MIN_PX : 0} maxSize="50%"><TeamSidebar store={store} /></SplitPane>
                <SplitPane minSize={300}>{pane}</SplitPane>
            </Split>
        ) : (
            <>
                {store.teamAvailable && <TeamSidebar store={store} />}
                {pane}
            </>
        )}
        {store.teamDialogOpen && <ProjectTeamDialog store={store} />}
        {store.usageOpen && <TeamUsage store={store} />}
        </div>
    );
}, AgentPaneStore);
