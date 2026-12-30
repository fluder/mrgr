import React, { useCallback, useEffect } from "react";
import { IObservableValue, observable } from "mobx";
import { observer } from "mobx-react-lite";
import { VirtualListHandle } from "@/components/toolkit/VirtualList";
import { appStore } from "@/app_store";
import { PromptEventStore } from "@/app_store/agent/PromptEvent.generated";
import { ChatBannerOptions, ChatList, useAskWhenEmpty } from "./c.ChatList";
import { TimelineItem } from "./c.TimelineItem";
import { forgetItemOpen } from "./c.ItemOpen";
import { WaitingMessages } from "./c.WaitingMessages";
import { AgentPaneStore } from "./store";

// The banners walk through the prompts typed by the user (not the ones mrgr composed).
const PROMPT_BANNERS: ChatBannerOptions<PromptEventStore> = {
    isTarget: item => item.type === "user" && !item.composed && !!item.content,
    text: item => item.content,
};

// Its own observer: the bottom banner coming or going re-renders this element only, not the list in it.
const TimelineWrap = observer(function TimelineWrap(props: {
    bannerBelow: IObservableValue<PromptEventStore | null> | null;  // null: no banners are shown
    tabId: string;
    wrapRef: React.Ref<HTMLDivElement>;
    order: number;
    children: React.ReactNode;
}) {
    const below = !!props.bannerBelow?.get();
    return (
        <div className={"agent_pane__timeline_wrap" + (below ? " agent_pane__timeline_wrap--banner_below" : "")} data-tab-id={props.tabId}
             ref={props.wrapRef} style={{ order: props.order }}>
            {props.children}
        </div>
    );
});

// One session tab of the strip: its timeline and, for the tab in use, the banners and the waiting messages.
export const SessionTimeline = observer(function SessionTimeline(props: {
    store: AgentPaneStore;
    tab: AgentPaneStore["allTabs"][number];
    isActive: boolean;
    position: number;  // place in the strip, which follows the tab order
    expanded: Set<string> | undefined;  // event ids of the rows opened by the user
    toggleExpanded: (tabId: string, eventId: string) => void;
    onList: (tabId: string, list: VirtualListHandle<PromptEventStore> | null) => void;
}) {
    const { store, tab, isActive, expanded } = props;
    const live: PromptEventStore[] = tab.session?.flat_history.slice() ?? [];  // reads the rows here: they change in place
    const history = store.historyFor(tab.id);
    const items = history.rows;  // older rows in front of the live ones
    const backend = store.tabSettingsFor(tab.id).backend;
    // Restored without its history (the server reads it in the background), the session may already hold new rows: the
    // saved place is one in the whole history.
    const loaded = !!tab.session?.loaded;
    // A capped history drops its oldest rows: the saved row index moves with them.
    useEffect(() => { if (loaded) store.followScrollPlace(tab.id); }, [loaded, live.length, live[0]?.event_id]);
    const wrap = useAskWhenEmpty(history, loaded && !items.length, isActive);
    const [bannerBelow] = React.useState(() => observable.box<PromptEventStore | null>(null, { deep: false }));
    const listRef = useCallback((list: VirtualListHandle<PromptEventStore> | null) => props.onList(tab.id, list), [tab.id, props.onList]);
    const renderItem = (item: PromptEventStore, index: number) => (
        <TimelineItem
            index={index}
            item={item}
            isExpanded={!!expanded?.has(item.event_id)}
            toggleExpanded={() => props.toggleExpanded(tab.id, item.event_id)}
            onOpenInCode={(path) => store.openFileInCode(path)}
            onOpenInReview={(path) => store.openFileInReview(path)}
            onLogin={backend ? () => { const current = store.tabSettingsFor(tab.id).backend; if (current) appStore.state.requestAgentLogin(current); } : undefined}
        />
    );
    return (
        <TimelineWrap bannerBelow={isActive && loaded && items.length > 0 && !history.search.open ? bannerBelow : null} tabId={tab.id} wrapRef={wrap} order={props.position}>
            <div className="agent_pane__timeline_list">  {/* the banners lie over the list, not over the lines below it */}
                {loaded && items.length > 0 ? (  // the list reads its saved place when it mounts: not before the history is loaded
                    <ChatList<PromptEventStore>
                        ref={listRef}
                        history={history}
                        itemKey={item => item.event_id}
                        renderItem={renderItem}
                        testId="agent-timeline"
                        active={isActive}
                        banners={isActive ? PROMPT_BANNERS : undefined}
                        bannerBelow={bannerBelow}
                        onTrim={forgetItemOpen}
                        memory={{ read: () => store.readScrollPlace(tab.id), write: memo => store.writeScrollPlace(tab.id, memo) }}
                    />
                ) : <div className="virtual_list__host" />}
            </div>
            {isActive && <WaitingMessages session={tab.session} />}
        </TimelineWrap>
    );
});
