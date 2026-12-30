import React from "react";
import { IObservableValue, observable, runInAction } from "mobx";
import { Observer, observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { VirtualList, ListView, VirtualListHandle, VirtualListProps } from "@/components/toolkit/VirtualList";
import type { ChatHistory } from "./history";
import { HitContext } from "./search/hit";
import { paintSearch } from "./search/paint";

const LIST_CLASSES = { host: "agent_pane__timeline_host", scroller: "agent_pane__timeline", row: "agent_pane__timeline_row", button: "agent_pane__scroll_btn" };

const PROMPT_BANNER_PX = 34;  // height of a prompt banner (padding + one line + border)
const BANNER_SLACK_PX = 4;  // a row scrolled to just below a banner (to the pixel) counts as in view, not under it

function PromptBanner(props: { side: "top" | "bottom"; text: string; onClick: () => void }) {
    return (
        <Clickable onClick={props.onClick}>
            <div className={`agent_pane__prompt_banner agent_pane__prompt_banner--${props.side}`}>{props.text}</div>
        </Clickable>
    );
}

// The rows the banners walk through, and what a banner says about one.
export type ChatBannerOptions<T> = { isTarget: (item: T) => boolean; text: (item: T) => string };

// The nearest target above the view and the nearest below it; none below a list that follows its end. A row hidden under
// a banner counts as outside the view, a partly visible one as in it.
function bannerTargets<T>(view: ListView<T>, isTarget: (item: T) => boolean) {
    let above = view.first - 1;
    while (above >= 0 && !isTarget(view.rows[above])) above--;
    let below = view.following ? view.rows.length : view.last + 1;
    while (below < view.rows.length && !isTarget(view.rows[below])) below++;
    return { top: view.rows[above] ?? null, bottom: view.rows[below] ?? null };
}

type Targets<T> = { top: IObservableValue<T | null>; bottom: IObservableValue<T | null> };

// Their own observer: a target changing while scrolling re-renders only the banners, not the list.
const Banners = observer(function Banners(props: { history: ChatHistory<any>; targets: Targets<any>; text: (item: any) => string; onGo: (item: any) => void }) {
    if (props.history.search.open) return null;
    const top = props.targets.top.get(), bottom = props.targets.bottom.get();
    return (
        <>
            {top !== null && <PromptBanner side="top" text={props.text(top)} onClick={() => props.onGo(top)} />}
            {bottom !== null && <PromptBanner side="bottom" text={props.text(bottom)} onClick={() => props.onGo(bottom)} />}
        </>
    );
});

// `banners` (optional) lie over the list: its owner's element around the list must be positioned.
// The list shows the rows of `history` (older ones in front of the live ones) and reads more of them as the first row
// comes near.
type ChatListProps<T> = Omit<VirtualListProps<T>, "classNames" | "items" | "startRoom" | "alignEnd" | "loadingStart" | "onNearStart" | "endOpen" | "onNearEnd" | "onEnd"> & {
    history: ChatHistory<any>;
    banners?: ChatBannerOptions<T>;
    bannerBelow?: IObservableValue<T | null>;  // holds the bottom banner's row, for an owner that makes room for it
};

function ChatListView<T>(props: ChatListProps<T>, ref: React.ForwardedRef<VirtualListHandle<T>>) {
    const { banners, bannerBelow, history, onViewChange, ...listProps } = props;
    const list = React.useRef<VirtualListHandle<T> | null>(null);
    const setList = React.useCallback((handle: VirtualListHandle<T> | null) => {
        // Without a list the chat stays as it was left: at its end or not.
        const left = !handle && list.current ? list.current.following() : null;
        if (handle) history.follows = () => handle.following();
        else if (left !== null) history.follows = () => left;
        history.shown = () => !!handle?.view();
        list.current = handle;
        if (typeof ref === "function") ref(handle);
        else if (ref) ref.current = handle;
    }, [ref, history]);
    const [targets] = React.useState<Targets<T>>(() => ({
        top: observable.box<T | null>(null, { deep: false }),
        bottom: bannerBelow ?? observable.box<T | null>(null, { deep: false }),
    }));
    const root = React.useRef<HTMLDivElement>(null);
    const current = React.useCallback(() => list.current, []);
    const viewChanged = () => {
        onViewChange?.();
        history.viewChanged();
        if (!banners) return;
        const view = list.current?.view(PROMPT_BANNER_PX - BANNER_SLACK_PX);
        if (!view) return;  // a hidden list keeps its banners
        const next = bannerTargets(view, banners.isTarget);
        runInAction(() => {  // a box set to the value it has tells nobody
            targets.top.set(next.top);
            targets.bottom.set(next.bottom);
        });
    };
    React.useLayoutEffect(viewChanged, [!!banners]);  // banners switched on for a list already there
    const goTo = (item: T) => list.current?.scrollToItem(props.itemKey(item), { offset: -PROMPT_BANNER_PX, smooth: true });
    const { memory, renderItem, itemKey } = listProps;
    // A list that starts anew for other rows begins where the history says.
    const placed = memory && { read: () => history.takeStart() ?? memory.read(), write: memory.write };
    return (
        <div className="chat_search__host" ref={root}>
            {banners && <Banners history={history} targets={targets} text={banners.text} onGo={goTo} />}
            <Observer>{() => (
                <VirtualList<T> key={history.epoch} {...listProps} memory={placed} items={history.rows as T[]} startRoom={history.hasRoom} alignEnd loadingStart={history.busy}
                                renderItem={(item, index) => <RowHit history={history} rowKey={itemKey(item)}>{renderItem(item, index)}</RowHit>}
                                endOpen={history.endOpen} onNearEnd={gesture => history.loadNewer(gesture)} onEnd={() => history.leaveWindow()}
                                onNearStart={(byUser, gesture) => history.load(byUser, gesture)} ref={setList} onViewChange={viewChanged} classNames={LIST_CLASSES} />
            )}</Observer>
            <SearchLayer history={history} active={props.active !== false} root={root} list={current} />
        </div>
    );
}

// Its own observer: a step to another hit re-renders the two rows it concerns.
const RowHit = observer(function RowHit(props: { history: ChatHistory<any>; rowKey: string; children: React.ReactNode }) {
    const hit = props.history.search.hit;
    return <HitContext.Provider value={hit?.key === props.rowKey ? hit : null}>{props.children}</HitContext.Provider>;
});

// The search over a list: the marks in the rows. Closed with the list, or when another list is in use.
const SearchLayer = observer(function SearchLayer(props: { history: ChatHistory<any>; active: boolean; root: React.RefObject<HTMLDivElement>; list: () => VirtualListHandle | null }) {
    const { search } = props.history;
    const open = search.open && props.active;
    React.useEffect(() => {
        const { history } = props;
        const firstKey = () => history.mayHaveEarlier || !history.rows.length ? null : history.keyOfRow(history.rows[0]);
        if (open && props.root.current) return paintSearch(props.root.current, search, props.list, firstKey);
    }, [open, search]);
    React.useEffect(() => () => search.close(), [search, props.active]);
    return null;
});

// The list of a chat: the messages of a member or the timeline of an agent session.
export const ChatList = React.forwardRef(ChatListView) as <T>(props: ChatListProps<T> & React.RefAttributes<VirtualListHandle<T>>) => React.ReactElement;

// A chat without rows has no list to ask for the earlier ones: it asks as soon as its element (`ref`) is on screen, also
// again after a failed request.
export function useAskWhenEmpty(history: ChatHistory<any> | null, empty: boolean, active = true) {
    const ref = React.useRef<HTMLDivElement>(null);
    React.useEffect(() => {
        const el = ref.current;
        if (!el || !active || !empty) return;
        // Also tells when an element mounted in a hidden pane gets its size.
        const shown = new ResizeObserver(() => {
            if (!el.clientWidth) return;
            shown.disconnect();
            history?.load(true);
        });
        shown.observe(el);
        return () => shown.disconnect();
    }, [history, empty, active]);
    return ref;
}
