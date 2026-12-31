import { Icon } from "@/components/toolkit/Icon";
import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { useKeyboardOverlap } from "@/components/toolkit/VirtualKeyboard/overlay";
import { container } from "@/utils/mobx";
import { useSwipe } from "@/utils/swipe";
import { TextInput } from "@/components/toolkit/TextInput";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { Clickable } from "@/components/toolkit/Clickable";
import { TabList, TAB_ACTIVE_ATTR, TAB_REORDER_ATTR, TAB_STICKY_END_ATTR, TAB_STICKY_START_ATTR } from "@/components/toolkit/Tabs/c.TabList";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { showTabMenu } from "@/components/toolkit/Tabs/showTabMenu";
import { Split, SplitPane } from "@/components/toolkit/Split";
import { TEAM_LIST_MIN_PX } from "@/utils/panes";
import { AgentPaneStore } from "./store";
import { forgetItemOpen } from "./c.ItemOpen";
import { VirtualListHandle } from "@/components/toolkit/VirtualList";
import { SelectionMenu } from "./c.SelectionMenu";
import { SessionTimeline } from "./c.SessionTimeline";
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
import { ChatSearchButton, ChatSearchFrame } from "./search/c.ChatSearch";
import { isImeKey } from "@/utils/ime";
import { ContextChips } from "./c.ContextChips";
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
import { usePromptHeight } from "./usePromptHeight";
import "./s.agent_pane.css";
import "./s.quote_bar.css";
import { QuoteBar } from "./quote";
import { AgentTools } from "./tools";


export const AgentPane = container((props: {
    store: AgentPaneStore;
}) => {
    const store = props.store;
    const lists = useRef<Map<string, VirtualListHandle<PromptEventStore>>>(new Map());
    const inputAreaRef = useRef<HTMLDivElement>(null);
    const timelineStripRef = useRef<HTMLDivElement>(null);
    useKeyboardOverlap(timelineStripRef);  // the list ends above the on-screen keyboard
    const [expandedItems, setExpandedItems] = useState<Map<string, Set<string>>>(new Map());  // event ids: rows shift when the oldest drops out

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

    // Stable, so that a render of the pane (each typed letter) leaves the timelines alone.
    const keepList = useCallback((tabId: string, list: VirtualListHandle | null) => {
        if (list) lists.current.set(tabId, list); else lists.current.delete(tabId);
    }, []);

    // Sending goes to the end at once and follows again, from wherever the list was.
    const sendPrompt = () => {
        if (store.canSendPrompt && store.isConnected && store.activeTabId) lists.current.get(store.activeTabId)?.scrollToEnd();
        store.sendPrompt();
    };

    // A closed tab leaves no per-tab state behind (its saved place, the open state of its rows).
    const knownTabs = useRef<Map<string, { id: string; session: { flat_history: Array<{ event_id: string }> } | null }>>(new Map());
    useEffect(() => {
        store.allTabs.forEach(tb => knownTabs.current.set(tb.id, tb));
        knownTabs.current.forEach((tb, id) => {
            if (store.allTabs.some(t => t.id === id)) return;
            knownTabs.current.delete(id);
            forgetItemOpen([...store.dropHistory(id), ...(tb.session?.flat_history ?? []).map(it => it.event_id)]);
            store.scrollPlaces.delete(id);
        });
    }, [store.allTabs.length]);

    const fitPromptHeight = usePromptHeight(inputAreaRef, store.promptParts.text);

    // A quote was added: focus the prompt, cursor after the typed text.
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
    // What stands over the input: also shown over the on-screen keyboard, which covers it.
    const quotes = store.promptParts.quotes;
    const quoteBars = quotes.length ? <>{quotes.map((text, i) => <QuoteBar key={i} text={text} onRemove={() => store.removePromptQuote(i)} />)}</> : null;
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

    // Narrow layout: the open team list lies over the pane, so "New session" takes the room beside it.
    const emptyShown = !memberTabActive && !store.activeTabId;
    const besideList = emptyShown && store.narrowLayout && store.teamAvailable && store.teamListOpen;

    // Ctrl+F searches the chat on screen while the focus is in the pane (elsewhere it stays what it was); Esc closes.
    const searchKeys = (e: React.KeyboardEvent) => {
        const search = store.shownHistory?.search;
        if (!search) return;
        const find = (e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.code === "KeyF";
        // A dialog over the page (a picture preview) keeps Esc: React hands its keys here from the portal too. Ctrl+F
        // does nothing then: the browser's own find would take the first Esc from the dialog.
        if (Array.from(document.querySelectorAll('[data-input-component="dialog"]')).some(d => d.getClientRects().length)) {
            if (find) e.preventDefault();
            return;
        }
        if (find) search.show();
        else if (e.key === "Escape" && search.open && !isImeKey(e)) search.close();
        else return;
        e.preventDefault();
        e.stopPropagation();
    };

    const showMemberTabMenu = (memberId: string, x: number, y: number) => showTabMenu(store.tabMenuStore, x, y, {
        close: () => store.closeMemberTab(memberId),
        closeOthers: () => store.closeMemberTabs(memberId),
        closeAll: () => store.closeMemberTabs(null),
    });

    const pane = (
        <div className="agent_pane" tabIndex={-1} onKeyDown={searchKeys} {...(memberTabActive ? {} : swipeHandlers)}
             onPointerDownCapture={e => {
                 const target = e.target as Element;
                 // "New session" closes the list on its click: closing on the press would move it from under the pointer.
                 if (!target.closest(".agent_pane__empty_btn")) store.closeTeamList();
                 // A tap on a control of the pane may open something over the chat: the selection and its menu go first.
                 if (e.pointerType === "touch" && !target.closest(".selection_menu")
                     && (!timelineStripRef.current?.contains(target) || target.closest(".waiting"))) {
                     document.getSelection()?.removeAllRanges();
                 }
             }}>
            <TabList
                className="agent_pane__tabs"
                fades
                activeKey={store.activeMemberId ?? store.activeTabId}
                onReorder={(group, from, to) => {
                    swipeNav.current = false;  // the strip jumps with its pages, no slide
                    if (group === "member") store.reorderMemberTabs(from, to);
                    else store.reorderSessionTabs(from, to);
                }}
                onHoldRelease={(group, index, x, y) => {
                    if (group === "member") showMemberTabMenu(store.memberTabs[index].member_id, x, y);
                }}
            >
                {store.teamAvailable && (
                    <Clickable onClick={() => store.toggleTeamList()}>
                        <button className={`agent_pane__team_toggle${store.teamListOpen ? " agent_pane__team_toggle--hidden" : ""}`} title={t("team_expand")} data-testid="team-toggle"
                                {...{ [TAB_STICKY_START_ATTR]: "" }}>
                            <Icon name="users" />{store.totalUnread > 0 && <span className="agent_pane__team_unread">{store.totalUnread}</span>}
                        </button>
                    </Clickable>
                )}
                {store.memberTabs.map(m => (
                    <Clickable key={`member-${m.member_id}`} onClick={() => store.openMemberTab(m.member_id)}>
                        <div className={`agent_pane__tab agent_pane__tab--member${store.activeMemberId === m.member_id ? " agent_pane__tab--active" : ""}`}
                             data-testid={`member-tab-${m.name}`}
                             {...{ [TAB_REORDER_ATTR]: "member" }}
                             onContextMenu={e => { e.preventDefault(); showMemberTabMenu(m.member_id, e.clientX, e.clientY); }}
                             {...(store.activeMemberId === m.member_id ? { [TAB_ACTIVE_ATTR]: "" } : {})}>
                            <MemberTabMark member={m} doerTask={store.runningDoerTask(m.member_id)} />
                            <span className="agent_pane__tab_label">{m.name}</span>
                            {m.unread > 0 && <span className="agent_pane__team_unread">{m.unread}</span>}
                            <Clickable stopPropagation onClick={() => store.closeMemberTab(m.member_id)}>
                                <button className="agent_pane__tab_close" title={t("team_close_tab")}><Icon name="x" line /></button>
                            </Clickable>
                        </div>
                    </Clickable>
                ))}
                {store.memberTabs.length > 0 && <span className="agent_pane__tab_separator" />}
                {store.allTabs.map(tab => (
                    <Clickable key={tab.id} onClick={() => { swipeNav.current = false; store.selectClaudeSession(tab.id); }}>
                        <div className={`agent_pane__tab${store.activeTabId === tab.id ? " agent_pane__tab--active" : ""}`}
                             {...(!store.activeMemberId && store.activeTabId === tab.id ? { [TAB_ACTIVE_ATTR]: "" } : {})}
                             {...(store.canOrderSessions && tab.session ? { [TAB_REORDER_ATTR]: "session" } : {})}>
                            <ActivityRing session={tab.session} />
                            <span className="agent_pane__tab_label" title={tabTitle(tab.session)}>{tabLabel(tab.session)}</span>
                            <Clickable stopPropagation onClick={() => store.changeConfirmCloseId(tab.id)}>
                                <button
                                    className="agent_pane__tab_close"
                                    title={t("agent_close_session")}
                                ><Icon name="x" line /></button>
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
                    <ChatSearchFrame history={store.shownHistory}>
                        <div className="agent_pane__timeline_strip_outer" ref={timelineStripRef}>
                            <div
                                className="agent_pane__timeline_strip"
                                data-animated={swipeNav.current || undefined}
                                style={{ transform: `translateX(${-activeIdx * 100}%)` }}
                            >
                                {/* In the DOM by id, placed by CSS order: a moved node would lose its scroll place. */}
                                {store.allTabs.map((tab, position) => ({ tab, position }))
                                    .sort((a, b) => a.tab.id.localeCompare(b.tab.id))
                                    .map(({ tab, position }) => (
                                    <SessionTimeline
                                        key={tab.id}
                                        position={position}
                                        store={store}
                                        tab={tab}
                                        isActive={tab.id === store.activeTabId}
                                        expanded={expandedItems.get(tab.id)}
                                        toggleExpanded={toggleExpanded}
                                        onList={keepList}
                                    />
                                ))}
                            </div>
                        </div>
                    </ChatSearchFrame>
                    <div className={`agent_pane__input_area${fileDrop.dragging ? " agent_pane__input_area--drop_target" : ""}`}
                         ref={inputAreaRef} {...fileDrop.handlers}>
                        <AgentTools store={store.tools} tab={store.activeTabId} />
                        <div className="agent_pane__controls" data-testid="agent-controls" data-streaming={store.isStreaming ? "true" : "false"}>
                            <SessionControls store={store} />
                            <Clickable onClick={() => store.toggleReadonlyMode()}>
                                <button
                                    className={`agent_pane__toggle_btn${store.readonlyMode ? " agent_pane__toggle_btn--active" : ""}`}
                                    title={t("agent_readonly_toggle")}
                                    disabled={store.settingsLocked}
                                ><Icon name="ban" line /></button>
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
                            <ChatSearchButton history={store.shownHistory} />
                            <RowMenu
                                testId="agent-actions"
                                items={[{ title: t("agent_stop"), content: <><Icon name="stop" line /> {t("agent_stop")}</>, value: "stop", isDisabled: !store.isStreaming }]}
                                onSelect={() => store.interruptClaudeSession()}
                            />
                        </div>
                        <ContextChips />
                        {draft && <DraftChips draft={draft} />}
                        {quoteBars}
                        <SelectionMenu key={store.activeTabId} getRoot={() => timelineStripRef.current} onQuote={(text) => store.quoteSelection(text)} />
                        <div className="agent_pane__input_row">
                            {draft && <AttachButton draft={draft} />}
                            <TextInput
                                value={store.promptParts.text}
                                isTextArea
                                submitOnEnter
                                placeholder={t("agent_placeholder")}
                                onChange={(v) => store.changePromptText(v)}
                                onEnter={sendPrompt}
                                onValueRendered={fitPromptHeight}
                                keyboardHeader={quoteBars}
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
                <div className={`agent_pane__empty${besideList ? " agent_pane__empty--beside" : ""}`}
                     style={besideList ? { paddingLeft: `calc(${store.overlayListWidth}px + 0.3125rem)` } : undefined}>
                    <Clickable onClick={() => { store.closeTeamList(); store.createClaudeSession(); }}>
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
                <ConfirmDialog focusStart="main"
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
        <div className={`agent_pane_layout${store.narrowLayout ? " agent_pane_layout--narrow" : ""}`} ref={layoutRef}
             style={teamSplit ? { "--team-list-width": `${store.teamListWidth}px` } as React.CSSProperties : undefined}>
        {teamSplit ? (
            <Split
                split="vertical"
                className="agent_pane_layout__split"
                sizes={[teamOpen ? store.teamListWidth : 0]}
                onChange={(sizes: number[]) => store.dragTeamList(sizes[0])}
                onDragEnd={() => store.commitTeamListWidth()}
            >
                <SplitPane minSize={TEAM_LIST_MIN_PX} maxSize="50%" collapsible><TeamSidebar store={store} /></SplitPane>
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
        <ContextMenu store={store.tabMenuStore} />
        </div>
    );
}, AgentPaneStore);
