import React from "react";
import { computed } from "mobx";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { mapMemory, VirtualListHandle } from "@/components/toolkit/VirtualList";
import { ChatList, useAskWhenEmpty } from "../c.ChatList";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { unsavedGuard } from "@/components/toolkit/UnsavedGuard";
import { TextInput } from "@/components/toolkit/TextInput";
import { usePromptHeight } from "../usePromptHeight";
import { Markdown, TimelineItem, TimelineRow } from "../c.TimelineItem";
import { UserText } from "../c.UserText";
import { FoldContext } from "../c.Folded";
import { AgentPaneStore, FIRST_TASK_KIND, MEMBER_TAB_PREFIX, MemberViewKind } from "../store";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import type { QueueItemData } from "@/app_store/agent/QueueItem.generated";
import type { AgentSessionStore } from "@/app_store/agent/AgentSession.generated";
import { AttachButton, AttachmentList, DraftChips, useFileDrop } from "../attachments";
import type { ProjectMemberStore } from "@/app_store/agent/ProjectMember.generated";
import type { TeamMessageData } from "@/app_store/agent/TeamMessage.generated";
import type { PromptEventStore } from "@/app_store/agent/PromptEvent.generated";
import { RowMenu } from "@/components/TeamSettings/c.RowMenu";
import { ContextUsage } from "../c.ContextUsage";
import { ChatSearchButton, ChatSearchFrame } from "../search/c.ChatSearch";
import { OpenAtHit } from "../search/hit";
import { ContextChips, SentContext } from "../c.ContextChips";
import { SelectionMenu } from "../c.SelectionMenu";
import { QuoteBar, QuoteBlock, QuoteButton } from "../quote";
import { ChatQuestion, MemberWaiting, QuestionActions } from "./c.Questions";
import { joinDraft, trimQuote } from "../quote/text";
import { MemberKnowledge } from "./MemberKnowledge";
import { NoticeChevron, NoticeDetails } from "./c.NoticeDetails";
import { outsideBlock } from "./c.Outside";
import { MoreLines } from "./c.MoreLines";
import { isFolded, useLineGroups } from "./lineGroups";
import { ActivityRing } from "../c.ActivityRing";
import { t } from "@/i18n";
import { emojisOnContextMenu, ReactButton, ReactionPicker, ReactionRow } from "./c.Reactions";
import { REACTION_USER, ReactionsStore } from "./reactions";
import { projectName } from "./usage";
import { MemberPinError, MemberPins, MessagePinButton } from "./c.Pins";
import "./s.team.css";
import { AgentTools } from "../tools";

const timeOf = (iso: string) => {
    const d = new Date(iso);
    return isNaN(d.getTime()) ? iso : d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
};

// A knowledge or reminder change line: "📌|⏰ <actor> <verb> (<kind or event>): <text>" (the sign is
// dropped from the label). Older ones carry no `kb` payload: header and text are all they have.
const NOTICE = /^(?:📌|⏰)\s*(.+?\s\([^)]*\)):\s*([\s\S]*)$/;
const parseNotice = (text: string) => {
    const m = NOTICE.exec(text);
    return m ? { header: m[1], body: m[2] } : null;
};

const noticeOf = (m: TeamMessageData) => m.sender === "mrgr" && (m.kind === "knowledge" || m.kind === "reminder") ? parseNotice(m.text) : null;

type View = MemberViewKind;

const WAITING_LINE_PX = 30;  // the waiting line lies over the top of the chat
const PIN_JUMP_ROOM_PX = 40;  // a message reached from the pin bar lands this far down: clear of the waiting line
const QUESTION_JUMP_ROOM_PX = 200;  // a waiting question lands further down, under the talk before it; less on a low screen

// One member's tab, laid out like an agent tab: the timeline (your messages with it, its session
// read-only, or its knowledge) above, the controls below. Only Chat has the input; it sends a
// team message to the member.
export const MemberView = observer(function MemberView(props: { store: AgentPaneStore; member: ProjectMemberStore }) {
    const { store, member } = props;
    const id = member.member_id;
    const view = store.memberView(id) as View;
    const talker = store.memberSession(member);
    const doerItem = store.memberDoerItem(id);
    const session = view === "doer" ? store.doerSession(doerItem) : talker;
    const draft = store.attachments(MEMBER_TAB_PREFIX + id);
    // The prompt panel stays in every view; it is only usable in the chat of a member that is on.
    const locked = view !== "chat" || !member.on;
    const fileDrop = useFileDrop(view === "chat" && member.on ? draft : null);
    const [error, setError] = React.useState<string | null>(null);
    const stripRef = React.useRef<HTMLDivElement>(null);
    // Makes room under the waiting line. Computed: the view renders again only when the line comes or goes.
    const hasWaiting = React.useMemo(() => computed(() => store.questions.openQuestions(store.team!, member).length > 0), [store, member]).get();
    const waitingOpen = view === "chat" && hasWaiting && store.questions.isListOpen(id);  // raises the chat over the page
    const chatListRef = React.useRef<VirtualListHandle>(null);
    const inputAreaRef = React.useRef<HTMLDivElement>(null);
    const [cursorRequest, setCursorRequest] = React.useState<{ pos: number } | null>(null);
    const [keyboardRequest, setKeyboardRequest] = React.useState<object | null>(null);  // Reply: type right away
    const quoteKey = MEMBER_TAB_PREFIX + id;
    const parts = store.draftParts(quoteKey, store.memberDraft(id));
    const fitPromptHeight = usePromptHeight(inputAreaRef, parts.text);
    // A quote was added: focus the input, cursor after the typed text.
    React.useLayoutEffect(() => {
        const el = inputAreaRef.current?.querySelector("textarea");
        if (!cursorRequest || !el) return;
        el.focus();
        el.setSelectionRange(cursorRequest.pos, cursorRequest.pos);
        el.scrollTop = el.scrollHeight;
    }, [cursorRequest]);
    React.useEffect(() => {
        // Only once the pane is measured: until then the layout may still change and build this view anew.
        if (store.messageFocus !== id || !store.layoutWidth) return;
        store.takeMessageFocus();
        store.closeTeamListOnPhone();  // in a narrow pane the list would lie over the chat
        // Not on touch screens: the focus would raise the keyboard unasked.
        if (!window.matchMedia("(pointer: coarse)").matches) inputAreaRef.current?.querySelector("textarea")?.focus({ preventScroll: true });  // the pane may still be sliding in
    }, [store.messageFocus, store.layoutWidth, id]);
    const setQuotes = (quotes: string[]) => store.changeMemberDraft(id, store.quotedDraft(quoteKey, quotes, parts.text));
    // Reads the draft when asked: a message row may hold this from an earlier render.
    const quote = (selected: string) => {
        const added = trimQuote(selected);
        if (store.memberView(id) !== "chat" || !member.on || !added) return;
        store.questions.closeList();  // a quote from the waiting list: on to the writing
        const now = store.draftParts(quoteKey, store.memberDraft(id));
        store.changeMemberDraft(id, store.quotedDraft(quoteKey, [...now.quotes, added], now.text));
        setCursorRequest({ pos: now.text.length });
    };
    const reply = store.team ? store.questions.replyOf(store.team, id) : null;
    const questionActions: QuestionActions = {
        disabled: !member.on,
        onAnswer: (message, answer) => {
            setError(null);
            store.pins.jumped();
            store.questions.click(store.team!, member, message, answer).catch((e: any) => setError(e?.message ?? String(e)));
        },
        onReply: (message) => {
            store.questions.reply(store.team!, id, message);
            setKeyboardRequest({});
            setCursorRequest({ pos: parts.text.length });
        },
    };
    // What stands over the input: also shown over the on-screen keyboard, which covers it.
    const replyBar = view === "chat" && reply
        ? <QuoteBar question text={reply.text} onRemove={() => store.questions.cancelReply(store.team!, id)} /> : null;
    const quoteBars = parts.quotes.map((text, i) => <QuoteBar key={i} text={text} onRemove={() => setQuotes(parts.quotes.filter((_, n) => n !== i))} />);
    const bars = replyBar || quoteBars.length > 0 ? <>{replyBar}{quoteBars}</> : null;
    const send = () => {
        setError(null);
        // A chat that was scrolled up jumps to the bottom at the click and follows again.
        if (store.canSendMember(id)) {
            store.pins.jumped();  // a read back to a pinned message ends here
            chatListRef.current?.scrollToEnd();
        }
        store.sendMemberMessage(id).catch((e: any) => setError(e?.message ?? String(e)));
    };
    const searching = !!store.shownHistory?.search.open;  // the pinned and waiting lines make way for the search field
    const viewBtn = (v: View, label: string) => (
        <Clickable onClick={() => v === "doer" ? store.openDoerView(id) : store.setMemberView(id, v)}>
            <button className={`agent_pane__toggle_btn${view === v ? " agent_pane__toggle_btn--active" : ""}`}
                    data-testid={`member-${v}-tab`}>
                <span className="member_view__view_label" title={label}>{label}</span>
                {(v === "talker" || v === "doer") && <ActivityRing session={v === "doer" ? store.doerActivity(id) : talker} />}
            </button>
        </Clickable>
    );

    return (
        <>
            <ChatSearchFrame history={store.shownHistory}>
                <div className={"agent_pane__timeline_strip_outer waiting_host" + (view === "chat" && hasWaiting && !searching ? " waiting_host--waiting" : "") + (waitingOpen && !searching ? " waiting_host--open" : "") + (view === "chat" && !searching && member.pins?.length ? " waiting_host--pinned" : "")} data-testid={`member-view-${member.name}`} ref={stripRef}
                     onAnimationEnd={e => { if (e.animationName === "pin_mark") store.pins.mark(null); }}>
                    {view === "chat" && !searching && <MemberPins store={store} member={member} />}
                    <div className="agent_pane__timeline_wrap">
                        {view === "chat" ? <MemberChat store={store} member={member} listRef={chatListRef} actions={questionActions} onQuote={quote} />
                            : view === "knowledge" ? <MemberKnowledge store={store} member={member} />
                            : view === "doer" ? <MemberDoer store={store} member={member} item={doerItem} session={session} />
                            : <MemberActivity store={store} member={member} session={session} empty={t("team_no_session").replace("{name}", member.name)} testId="member-talker" />}
                    </div>
                    {view === "chat" && !searching && <MemberWaiting store={store} member={member} actions={questionActions} />}
                </div>
            </ChatSearchFrame>
            <SelectionMenu getRoot={() => stripRef.current} onQuote={quote} />
            <div ref={inputAreaRef} className={`agent_pane__input_area${locked ? " agent_pane__input_area--locked" : ""}${fileDrop.dragging ? " agent_pane__input_area--drop_target" : ""}`} {...fileDrop.handlers}>
                <AgentTools store={store.tools} tab={store.activeTabId!} />
                <div className="member_view__row">
                    <div className="agent_pane__controls member_view__controls">
                        {viewBtn("chat", t("team_chat"))}
                        {viewBtn("talker", t("team_talker"))}
                        {viewBtn("doer", t("team_doer"))}
                        <span className="member_view__spacer" />
                        <ContextUsage session={session} />
                        <ChatSearchButton history={store.shownHistory} />
                        <RowMenu
                            testId="member-actions"
                            // Knowledge is a view reached from this menu, so the button stands for it while open.
                            active={view === "knowledge"}
                            items={[
                                { title: t("team_knowledge"), value: "knowledge",
                                  content: <span className={view === "knowledge" ? "member_view__menu_current" : undefined} data-testid="member-knowledge-entry"><Icon name="menu" line /> {t("team_knowledge")}</span> },
                                { title: t("agent_stop"), content: <><Icon name="stop" line /> {t("agent_stop")}</>, value: "stop", isDisabled: !session?.is_streaming },
                                { title: t("team_rotate"), content: <><Icon name="refresh" line /> {t("team_rotate")}</>, value: "rotate", isDisabled: !talker },
                            ]}
                            onSelect={(v) => {
                                if (v === "knowledge") store.setMemberView(id, "knowledge");
                                else if (v === "stop") session?.interrupt();
                                else store.team?.rotate(id).catch((e: any) => setError(e?.message ?? String(e)));
                            }}
                        />
                    </div>
                </div>
                {member.error && <div className="member_view__status member_view__status--error">{member.error}</div>}
                {error && <div className="member_view__status member_view__status--error">{error}</div>}
                {view === "chat" && <MemberPinError store={store} member={member} />}
                {member.last_rotation && <div className="member_view__status">{t("team_rotated_at").replace("{time}", timeOf(member.last_rotation))}</div>}
                {view === "chat" && !member.on && (
                    <div className="member_view__status">{t("team_member_off").replace("{name}", member.name)}</div>
                )}
                <ContextChips />
                <DraftChips draft={draft} />
                {bars}
                <div className="agent_pane__input_row">
                    <AttachButton draft={draft} disabled={locked} />
                    <TextInput
                        value={parts.text}
                        isTextArea
                        submitOnEnter
                        disabled={locked}
                        placeholder={t("team_message_placeholder").replace("{name}", member.name)}
                        onChange={(v) => store.changeMemberDraft(id, joinDraft(parts.quotes, v))}
                        onEnter={() => !locked && send()}
                        onValueRendered={fitPromptHeight}
                        keyboardHeader={bars}
                        keyboardRequest={keyboardRequest}
                    />
                    <Clickable onClick={() => !locked && send()}>
                        <button className="agent_pane__send_btn" data-testid="member-send" disabled={locked || !store.canSendMember(id)}>{t("agent_send")}</button>
                    </Clickable>
                </div>
            </div>
        </>
    );
});

// Your direct messages with the member (and those of Telegram people and linked projects, read-only), as timeline rows.
const MemberChat = observer(function MemberChat(props: { store: AgentPaneStore; member: ProjectMemberStore; listRef: React.RefObject<VirtualListHandle>; actions: QuestionActions; onQuote: (text: string) => void }) {
    const { store, member } = props;
    const team = store.team!;
    const id = member.member_id;
    const [expanded, setExpanded] = React.useState<Set<string>>(new Set());  // message ids, "<id>/<part>"
    const toggle = (mid: string) => setExpanded(prev => {
        const next = new Set(prev);
        if (next.has(mid)) next.delete(mid); else next.add(mid);
        return next;
    });
    // The live messages are the ones the server picks (member.chat); earlier ones come from the history.
    const history = store.chatHistoryFor(id);
    const messages = history.rows;
    // One per chat: the mounted picker keeps the store it was given first. A reconnect brings a new team object.
    const [reactions] = React.useState(() => new ReactionsStore((msgId, emoji) => store.team!.react(msgId, emoji)));
    const nameOf = (by: string) => by === REACTION_USER ? t("team_you") : by === id ? member.name : by;
    const tgName = (party: string) => team.telegram_people?.[party] || party;  // the block's line says Telegram

    const lineGroups = useLineGroups(id, messages, m => noticeOf(m) !== null);
    const emptyRef = useAskWhenEmpty(history, !messages.length);

    // A search hit in a folded line: the group opens.
    const hit = history.search.hit;
    React.useLayoutEffect(() => {
        const group = hit ? lineGroups.get(hit.key) : undefined;
        if (isFolded(group)) group!.toggle();
    }, [hit?.serial]);

    // A press on the pin bar: mark the message and bring it into view.
    const jump = store.pins.jump?.memberId === id ? store.pins.jump : null;
    const jumpGroup = jump ? lineGroups.get(jump.id) : undefined;
    const jumpFolded = isFolded(jumpGroup);
    const jumpAt = jump ? messages.findIndex(m => m.id === jump.id) : -1;
    const wasRead = React.useRef(false);  // this press had to read the history
    // A waiting question near the first loaded row: the talk before it is read first.
    const short = !!jump?.context && jumpAt >= 0 && jumpAt < jump.context && history.mayHaveEarlier && store.pins.ready !== jump;
    React.useLayoutEffect(() => {
        if (!jump) {
            wasRead.current = false;
            return;
        }
        if (jumpAt < 0 || short) {
            wasRead.current = true;
            store.pins.seek(history);  // runs on once the message is there
            return;
        }
        if (jumpFolded) {  // unfold first: this runs again once the line shows
            jumpGroup!.toggle();
            return;
        }
        store.pins.mark(jump.id);
        const list = props.listRef.current;
        const covered = jumpAt > 0 && member.questions.length ? WAITING_LINE_PX : 0;  // the first row has its own room
        // No scroll for a row already in view: one that cannot move would leave the list thinking it was scrolled up.
        // A far way through rows just read is not animated.
        // A waiting question is always placed: the chat then stays there and new messages do not move it.
        const room = jump.context ? Math.min(QUESTION_JUMP_ROOM_PX, Math.round(window.innerHeight / 4)) : PIN_JUMP_ROOM_PX;
        if (list && (jump.context || !list.isRowInView(jump.id, covered))) list.scrollToItem(jump.id, { offset: -room, smooth: !wasRead.current });
        wasRead.current = false;
        store.pins.jumped();  // only now: the list has left its end, so the rows read stay
    }, [jump, jumpFolded, jumpAt >= 0, short]);
    React.useEffect(() => () => { store.pins.jumped(); store.pins.mark(null); }, []);  // leaving the chat: no read, no old mark on return

    // Opening the chat marks this member's messages to you as read.
    React.useEffect(() => {
        if (member.unread > 0) team.mark_read(id).catch(() => {});
    }, [member.unread, id]);

    const lastMine = [...messages].reverse().find(m => m.sender === "user");
    const queued = !history.endOpen && lastMine && (lastMine.state === "queued" || lastMine.state === "held") && member.state === "working";

    if (messages.length === 0) {
        return <div className="member_chat__empty" data-testid="member-chat" ref={emptyRef}>{t("team_chat_empty").replace("{name}", member.name)}</div>;
    }
    const renderItem = (index: number, m: TeamMessageData) => {
        if (m.kind === FIRST_TASK_KIND) {
            return (
                <TimelineRow index={index} kind="result" label={null} className="member_view__first_task">
                    <div className="agent_pane__item_content member_view__first_task_box" data-testid="first-task-notice">{t("team_first_task_hint")}</div>
                </TimelineRow>
            );
        }
        const mine = m.sender === "user";
        const system = m.sender === "mrgr";
        const toProject = m.recipient.startsWith("project:");
        const sender = mine ? t("team_you") : system ? "mrgr"
            : m.sender.startsWith("project:") ? m.party_name ? t("team_member_of_project").replace("{name}", m.party_name).replace("{project}", projectName(team, m.sender)) : projectName(team, m.sender)
            : toProject ? `${member.name} → ${projectName(team, m.recipient)}`
            : m.sender.startsWith("tg:") ? tgName(m.sender)
            : m.recipient.startsWith("tg:") ? `${member.name} → ${tgName(m.recipient)}` : member.name;
        const group = lineGroups.get(m.id);
        if (isFolded(group)) return null;
        const notice = noticeOf(m);
        const open = expanded.has(m.id);
        const older = history.isOlder(m.id);  // the server takes reactions on a chat's latest messages only
        const outside = outsideBlock(team, messages, index);
        const label = (<>
            {outside.line}
            <span className="member_view__label">
                {notice
                    ? <Clickable onClick={() => toggle(m.id)}>
                        <button className="member_view__notice" aria-expanded={open} data-testid={`${m.kind === "reminder" ? "reminder" : "kb"}-notice-toggle`}>
                            <NoticeChevron open={open} />
                            <span className="member_view__sender">{notice.header}</span>
                        </button>
                    </Clickable>
                    : <span className="member_view__sender">{sender}</span>}
                {m.task && (
                    <Clickable onClick={() => unsavedGuard.guardLeave(() => appStore.state.showTeamTask(m.task))}>
                        <button className="member_view__task">#{m.task}{m.event ? ` · ${m.event}` : ""}</button>
                    </Clickable>
                )}
                <span className="member_view__time">{timeOf(m.at)}</span>
                <ReactionRow store={reactions} message={m} nameOf={nameOf} readOnly={older} />
                {!older && <ReactButton store={reactions} msgId={m.id} />}
                {member.on && m.text && <QuoteButton onPress={() => props.onQuote(m.text)} />}
                <MessagePinButton store={store} member={member} message={m} />
                {mine && m.state === "queued" && <span className="member_view__queued">{t("team_queued")}</span>}
                {toProject && m.state === "held" && <span className="member_view__paused">{t("team_held")}</span>}
                {m.state === "dropped" && <span className="member_view__paused">{t("team_not_delivered")}</span>}
                {m.state === "paused" && <span className="member_view__paused" title={t("team_paused_hint")}>{t("team_paused")}</span>}
            </span>
        </>);
        const { question, answer_to } = m;
        // An answer right after its question needs no quote, unless the question's text changed since; change lines between them are no messages.
        let before = index - 1;
        while (before >= 0 && noticeOf(messages[before])) before--;
        const quoted = answer_to && (messages[before]?.id !== answer_to.id || messages[before].text !== answer_to.text) ? answer_to : null;
        const row = (
            <FoldContext.Provider value={{ row: m.id, open: expanded, toggle }}>
            <TimelineRow index={index} kind={mine ? "user" : system ? "result" : "assistant"} label={label}
                         onContextMenu={older ? undefined : emojisOnContextMenu(reactions, m.id)}
                         className={store.pins.marked === m.id ? `${outside.className ?? ""} agent_pane__item--pin_mark`.trim() : outside.className}>
                {quoted && <div className="agent_pane__item_content"><QuoteBlock question text={quoted.text} /></div>}
                {question ? <ChatQuestion store={store} member={member} message={m} actions={props.actions} />
                    : !m.text ? null : notice ? (<>
                        <OpenAtHit text={notice.body} isOpen={open} toggle={() => toggle(m.id)} />
                        {open && <>
                            <Markdown text={notice.body} />
                            <NoticeDetails message={m} members={team.members} open={expanded.has(`${m.id}/details`)} toggle={() => toggle(`${m.id}/details`)} />
                        </>}
                    </>)
                    : mine || system
                    ? <UserText text={m.text} markdown={!mine} isExpanded={expanded.has(m.id)} toggle={() => toggle(m.id)} />
                    : <Markdown text={m.text} untrusted={m.sender.startsWith("project:")} />}
                <SentContext files={m.context_files} refs={m.context_refs} />
                <AttachmentList items={m.attachments} />
            </TimelineRow>
            </FoldContext.Provider>
        );
        return group?.head ? <>{row}<MoreLines group={group} /></> : row;
    };
    return (
        <>
            <ChatList ref={props.listRef} history={history} itemKey={m => m.id} renderItem={(m, i) => renderItem(i, m)} testId="member-chat" isFolded={m => isFolded(lineGroups.get(m.id))} memory={mapMemory(store.listMemos, `${id}:chat`)} />
            <ReactionPicker store={reactions} />
            {reactions.error && <div className="member_view__status member_view__status--error">{reactions.error}</div>}
            {queued && <div className="agent_pane__thinking">{t("team_queued_working").replace("{name}", member.name)}</div>}
        </>
    );
});

// A session's timeline, read-only: the agent tab's timeline.
const MemberActivity = observer(function MemberActivity(props: { store: AgentPaneStore; member: ProjectMemberStore; session: AgentSessionStore | null; empty: string; testId: string }) {
    const { store, session } = props;
    const [expanded, setExpanded] = React.useState<Set<string>>(new Set());  // event ids: rows shift when the oldest drops out
    const history = session ? store.historyFor(session.id) : null;
    const items: PromptEventStore[] = session?.loaded ? history!.rows : [];  // reads the rows here: they change in place
    const emptyRef = useAskWhenEmpty(history, !!session?.loaded && !items.length);
    if (!session) {
        return <div className="member_chat__empty">{props.empty}</div>;
    }
    if (!session.loaded) {  // restored without its history: the server reads it in the background
        return <div className="member_chat__empty" data-testid={`${props.testId}-loading`}><span className="member_view__spinner" role="status" aria-label={t("team_session_loading")} /></div>;
    }
    const toggle = (i: string) => setExpanded(prev => {
        const next = new Set(prev);
        if (next.has(i)) next.delete(i); else next.add(i);
        return next;
    });
    if (!items.length) {
        return <div className="virtual_list__host" data-testid={props.testId} ref={emptyRef} />;
    }
    return (
        <ChatList<PromptEventStore>
            key={session.id}
            history={history!}
            itemKey={item => item?.event_id}
            testId={props.testId}
            memory={mapMemory(store.listMemos, `${props.member.member_id}:${props.testId}:${session.id}`)}
            renderItem={(item, index) => (
                <TimelineItem index={index} item={item} showTime isExpanded={expanded.has(item.event_id)} toggleExpanded={() => toggle(item.event_id)}
                              onOpenInCode={(path) => store.openFileInCode(path)} onOpenInReview={(path) => store.openFileInReview(path)} />
            )}
        />
    );
});

const ITEM_STATE = {
    queued: "team_doer_state_queued", held: "team_doer_state_held", running: "team_doer_state_running", done: "team_doer_state_done",
    failed: "team_doer_state_failed", removed: "team_doer_state_removed",
} as const;

const itemTitle = (item: QueueItemData) => {
    const text = item.instruction.replace(/\s+/g, " ").trim();
    const state = item.state === "held" && item.blocked ? t("team_doer_state_blocked") : t(ITEM_STATE[item.state as keyof typeof ITEM_STATE] ?? "team_doer_state_queued");
    const priority = item.priority !== 0 ? ` · p${item.priority}` : "";
    return `#${item.task} · ${state}${priority} · ${text.length > 50 ? text.slice(0, 50) + "…" : text}`;
};

// What the picked queue item carries besides its session: hold / blocked state, priority marks, attached knowledge, member counters.
const DoerItemInfo = observer(function DoerItemInfo(props: { store: AgentPaneStore; member: ProjectMemberStore; item: QueueItemData }) {
    const { store, member, item } = props;
    const stats = store.team?.doer_stats?.[member.member_id];
    const kb = (store.team?.knowledge ?? []).filter(e => e.member === member.member_id && item.kb.includes(e.id));
    const marks = [
        item.priority !== 0 && t("team_item_priority").replace("{n}", String(item.priority)),
        item.jump && t("team_item_next"),
        item.interrupted_at && item.state === "queued" && t("team_item_interrupted"),
    ].filter(Boolean);
    return (
        <div className="member_view__item_info" data-testid="member-doer-info">
            {marks.length > 0 && <div className="member_view__item_marks">{marks.join(" · ")}</div>}
            {item.state === "held" && (
                <div className="member_view__item_note" data-testid="member-doer-held">
                    {(item.blocked ? t("team_item_blocked") : t("team_item_held")).replace("{text}", (item.blocked ? item.question : item.hold_reason) || "—")}
                </div>
            )}
            {item.answer && <div className="member_view__item_note">{t("team_item_answer").replace("{text}", item.answer)}</div>}
            {kb.length > 0 && (
                <details className="member_view__item_kb" data-testid="member-doer-kb">
                    <summary>{t("team_item_kb")} ({kb.length})</summary>
                    <ul>{kb.map(e => <li key={e.id}>#{e.id} · {e.text}</li>)}</ul>
                </details>
            )}
            {stats && (
                <div className="member_view__item_marks" data-testid="member-doer-stats">
                    {t("team_doer_stats").replace("{done}", String(stats.done ?? 0)).replace("{blocked}", String(stats.blocked ?? 0))
                        .replace("{follow_ups}", String(stats.follow_ups ?? 0)).replace("{kb_saved}", String(stats.kb_saved ?? 0)).replace("{kb_sent}", String(stats.kb_sent ?? 0))}
                </div>
            )}
        </div>
    );
});

// The picked item's result: one "Result" line, collapsed by default; expanding slides the text down (own scroll when long).
function DoerResult(props: { text: string }) {
    const [open, setOpen] = React.useState(false);
    return (
        <div className={`member_view__status member_view__doer_result${open ? " member_view__doer_result--open" : ""}`} data-testid="member-doer-result">
            <Clickable onClick={() => setOpen(!open)}>
                <button className="member_view__doer_result_head" aria-expanded={open} data-testid="member-doer-result-toggle">
                    <span className="member_view__doer_result_arrow"><Icon name="chevron-right" line /></span> {t("team_doer_result")}
                </button>
            </Clickable>
            <div className="member_view__doer_result_body"><div className="member_view__doer_result_text">{props.text}</div></div>
        </div>
    );
}

// The doer view: the queue's items as a select (open ones, then the 5 latest finished) above the picked item's session.
const MemberDoer = observer(function MemberDoer(props: { store: AgentPaneStore; member: ProjectMemberStore; item: QueueItemData | null; session: AgentSessionStore | null }) {
    const { store, member, item, session } = props;
    const id = member.member_id;
    const [confirmReset, setConfirmReset] = React.useState(false);
    const [error, setError] = React.useState<string | null>(null);
    const options = store.memberDoerItems(id).map(i => ({ title: itemTitle(i), value: i.id }));
    const reset = () => {
        setConfirmReset(false);
        setError(null);
        store.team?.ui_reset_generic(id).catch((e: any) => setError(e?.message ?? String(e)));
    };
    if (!item) {
        return <div className="member_chat__empty" data-testid="member-doer-empty">{t("team_doer_empty").replace("{name}", member.name)}</div>;
    }
    return (
        <>
            <div className="member_view__doer_bar" data-testid="member-doer-bar">
                <SelectInput className="member_view__doer_select" value={item.id} options={options} onChange={v => v && store.setDoerPick(id, v)} />
                {item.task === "generic" && (
                    <Clickable onClick={() => setConfirmReset(true)}>
                        <button className="agent_pane__toggle_btn" title={t("team_generic_reset_hint")} data-testid="member-generic-reset">⟲ {t("team_generic_reset")}</button>
                    </Clickable>
                )}
            </div>
            <DoerItemInfo store={store} member={member} item={item} />
            {error && <div className="member_view__status member_view__status--error">{error}</div>}
            {item.state === "done" && item.result && <DoerResult key={item.id} text={item.result} />}
            <MemberActivity store={store} member={member} session={session} testId="member-doer"
                            empty={t("team_doer_not_started")} />
            {confirmReset && (
                <ConfirmDialog focusStart="cancel" title={t("team_generic_reset")} message={t("team_generic_reset_confirm").replace("{name}", member.name)}
                               confirmLabel={t("team_generic_reset")} danger onConfirm={reset} onCancel={() => setConfirmReset(false)} />
            )}
        </>
    );
});
