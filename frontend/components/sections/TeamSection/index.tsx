import React, { useLayoutEffect, useMemo, useRef, useState } from "react";
import { computed } from "mobx";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import { MemberState } from "@/components/AgentPane/team/c.MemberState";
import { memberState } from "@/components/AgentPane/team/member";
import { t } from "@/i18n";
import { Dialog } from "@/components/toolkit/Dialog";
import { TeamSectionStore, MemberCard, TaskNode, SearchableList, notePreview, partyName, taskTitle, taskTree } from "./store";
import { TaskDetail } from "./c.TaskDetail";
import { NewTask } from "./c.NewTask";
import { TeamLayout } from "./c.TeamLayout";
import { RowTags } from "./c.RowTags";
import "@/components/AgentPane/s.agent_pane.css";
import "@/components/toolkit/VirtualList/s.virtual_list.css";
import "./s.team_section.css";
import { TextInput } from "@/components/toolkit/TextInput";

// Team section: the board, or the task opened from it (or from a task link elsewhere).
export const TeamSection = container((props: { store: TeamSectionStore }) => {
    const { store } = props;
    const team = store.team;
    if (!team) return <div className="team_section team_section--empty">{t("team_no_team")}</div>;
    const task = store.openedTask;
    return (
        <div className="team_section" data-testid="team-section">
            <TeamLayout store={store} task={task}>
                <div className="team_section__page">
                    {task ? <TaskDetail key={task.id} team={team} task={task} onBack={() => store.showTask(null)} /> : <Board store={store} />}
                </div>
            </TeamLayout>
            {store.collapseNotice && (
                <div className="team_section__notice" role="alert" data-testid="board-collapse-notice" onClick={() => store.dismissCollapseNotice()}>{store.collapseNotice}</div>
            )}
        </div>
    );
}, TeamSectionStore);

const Board = observer(function Board(props: { store: TeamSectionStore }) {
    const { store } = props;
    const anchor = useRef<HTMLDivElement>(null);
    const scrollerRef = useRef<HTMLElement | null>(null);
    const [away, setAway] = useState(false);
    const [barH, setBarH] = useState(0);
    // The page scrolls in the layout's main pane, which outlives the board: put the saved offset back before the
    // first paint of the board, and keep tracking it while the board is shown (stops on unmount, so the
    // task page's shorter content doesn't overwrite it).
    useLayoutEffect(() => {
        const scroller = anchor.current?.closest<HTMLElement>(".team_section__main");
        if (!scroller) return;
        scrollerRef.current = scroller;
        scroller.scrollTop = store.boardScroll;
        setAway(scroller.scrollTop > 0);
        const onScroll = () => { store.setBoardScroll(scroller.scrollTop); setAway(scroller.scrollTop > 0); };
        scroller.addEventListener("scroll", onScroll, { passive: true });
        return () => scroller.removeEventListener("scroll", onScroll);
    }, [store]);
    // The button hangs just below the sticky search bar: measure the bar's height when the button appears.
    useLayoutEffect(() => {
        if (away) setBarH(anchor.current?.parentElement?.querySelector<HTMLElement>(".team_section__search")?.getBoundingClientRect().height ?? 0);
    }, [away]);
    return (
        <>
            <div ref={anchor} hidden />
            {away && (
                <div className="team_section__scroll_top" style={{ top: `calc(${barH}px + 0.75rem)` }}>
                    {/* Blur first: a focused control that goes away mid-scroll aborts the smooth scroll. */}
                    <Clickable onClick={() => { (document.activeElement as HTMLElement | null)?.blur(); scrollerRef.current?.scrollTo({ top: 0, behavior: "smooth" }); }}>
                        <button className="virtual_list__scroll_btn agent_pane__scroll_btn team_section__scroll_top_btn" title={t("team_board_to_top")} aria-label={t("team_board_to_top")}
                                data-testid="board-to-top"><Icon name="arrow-up" line /></button>
                    </Clickable>
                </div>
            )}
            <Part title={t("team_board_now")} testId="board-now" aside={<NowSwitch store={store} />}>
                {store.nowMode === "tasks" ? (
                    <>
                        {/* The empty-state text only shows when there are no running and no queued/held rows. */}
                        {(store.active.length > 0 || store.queued.length === 0) && <TaskList store={store} tasks={store.active} place="now" />}
                        {store.queued.length > 0 && (
                            <div className="team_section__list" style={store.active.length > 0 ? { marginTop: "0.25rem" } : undefined} data-testid="board-now-queued">
                                {store.queued.map(q => <TaskRow key={q.id} store={store} task={q.task} by={q.member} itemHeld={q.held ?? "queued"} />)}
                            </div>
                        )}
                    </>
                ) : (
                    <div className="team_section__members">
                        {store.memberCards.map(card => <Member key={card.member.member_id} store={store} card={card} />)}
                    </div>
                )}
            </Part>
            {store.nowMode !== "tasks" && store.queued.length > 0 && (
                <Part title={t("team_board_queue")} count={store.queued.length} testId="board-queue">
                    <div className="team_section__list">
                        {store.queued.map(q => <TaskRow key={q.id} store={store} task={q.task} by={q.member} itemHeld={q.held} />)}
                    </div>
                </Part>
            )}
            <Part title={t("team_board_open")} count={store.open.length} testId="board-open">
                <SearchedList store={store} tasks={store.open} list="open" />
            </Part>
            <Part title={t("team_board_closed")} count={store.closed.length} testId="board-closed"
                  open={store.closedOpen} onToggle={store.toggleClosed}>
                <SearchedList store={store} tasks={store.closed} list="closed" />
            </Part>
            <Part title={t("team_new_task")}>
                <NewTask team={store.team!} />
            </Part>
            <NoteDialog store={store} />
        </>
    );
});

// Team | Tasks switch of the 'Now' part.
const NowSwitch = observer(function NowSwitch(props: { store: TeamSectionStore }) {
    const { store } = props;
    const modes = [["team", t("team_board_now_team")], ["tasks", t("team_board_now_tasks")]] as const;
    return (
        <span className="team_section__switch" role="tablist" data-testid="board-now-switch">
            {modes.map(([mode, label]) => (
                <Clickable key={mode} onClick={() => store.setNowMode(mode)}>
                    <button className={`team_section__switch_btn${store.nowMode === mode ? " team_section__switch_btn--active" : ""}`}
                            role="tab" aria-selected={store.nowMode === mode}>{label}</button>
                </Clickable>
            ))}
        </span>
    );
});

// A titled part of the board; collapsible when it has onToggle; aside = controls at the end of the title row.
function Part(props: { title: string; count?: number; open?: boolean; onToggle?: () => void; aside?: React.ReactNode; testId?: string; children: React.ReactNode }) {
    const { title, count, open = true, onToggle, aside, testId, children } = props;
    const label = (
        <>
            {onToggle && <span><Icon name={open ? "chevron-down" : "chevron-right"} line /></span>}
            {title}
            {count !== undefined && <span className="team_section__count">{count}</span>}
        </>
    );
    return (
        <section className="team_section__part" data-testid={testId}>
            {onToggle ? (
                <Clickable onClick={onToggle}>
                    <button className="team_section__part_title team_section__part_title--toggle" aria-expanded={open}>{label}</button>
                </Clickable>
            ) : (
                <div className="team_section__part_title">{label}{aside}</div>
            )}
            {open && children}
        </section>
    );
}

// Lists that change how rows look: in Open, held tasks name their holder (the list isn't a member's own);
// in Closed, rows don't say they're closed.
type ListKind = SearchableList;

// A list with its own search bar on top; the bar sticks to the top of the board while its list scrolls by.
const SearchedList = observer(function SearchedList(props: { store: TeamSectionStore; tasks: TeamTaskData[]; list: SearchableList }) {
    const { store, tasks, list } = props;
    const query = store.listQueries[list];
    const result = store.searchList(list, tasks);
    const searching = !!query.trim();
    return (
        <>
            <div className="team_section__search" data-testid={`board-search-${list}`}>
                <TextInput className="teams_settings__input team_section__search_input" placeholder={t("team_board_search_placeholder")}
                       value={query} onChange={v => store.setListQuery(list, v)} />
                {searching && <span className="team_section__search_count">{t("team_board_search_count").replace("{n}", String(result.matches))}</span>}
                {query && (
                    <Clickable onClick={() => store.setListQuery(list, "")}>
                        <button className="team_section__search_clear" title={t("team_board_search_clear")}><Icon name="x" line /></button>
                    </Clickable>
                )}
            </div>
            <TaskList store={store} tasks={result.tasks} place={list} list={list} searching={searching} />
        </>
    );
});

const TaskList = observer(function TaskList(props: { store: TeamSectionStore; tasks: TeamTaskData[]; place: string; list?: ListKind; searching?: boolean }) {
    const { store, tasks, place, list, searching } = props;
    if (tasks.length === 0) return <div className="team_section__empty">{t(searching ? "team_board_search_none" : "team_board_empty")}</div>;
    return (
        <div className="team_section__list">
            {taskTree(tasks).map(node => <TaskTreeNode key={node.task.id} store={store} node={node} place={place} list={list} searching={searching} />)}
        </div>
    );
});

// A task, or a story with its tasks under it; the caret in the left gutter collapses the story.
// A live story's closed tasks are hidden behind "+N closed" at the end of its tasks (tagged closed when shown).
// place: where the tree is shown (a list or a member card); expand/collapse and 'show closed' are kept per place.
const TaskTreeNode = observer(function TaskTreeNode(props: { store: TeamSectionStore; node: TaskNode; place: string; list?: ListKind; searching?: boolean }) {
    const { store, node, place, list, searching } = props;
    const { task, children } = node;
    const closedCount = store.closedOf(task.id).length;
    if (children.length === 0 && closedCount === 0) return <TaskRow store={store} task={task} list={list} holderFirst={place === "now"} />;
    // While searching, stories are open so the matches show.
    const collapsed = !searching && store.isCollapsed(task.id);
    const showsClosed = store.showsClosed(place, task.id);
    return (
        <div className="team_section__story" data-testid={`task-story-${task.id}`}>
            <div className="team_section__story_head">
                <Clickable onClick={() => store.toggleStory(task.id)}>
                    <button className="team_section__caret" aria-expanded={!collapsed}
                            title={t(collapsed ? "team_board_expand" : "team_board_collapse")}>
                        <svg className="team_section__caret_icon" viewBox="0 0 8 7" aria-hidden="true">
                            <path d={collapsed ? "M0 0 L8 3.5 L0 7 Z" : "M0 0 L8 0 L4 7 Z"} />
                        </svg>
                    </button>
                </Clickable>
                <TaskRow store={store} task={task} list={list} holderFirst={place === "now"} collapsed={collapsed} />
            </div>
            {!collapsed && (
                <div className="team_section__list team_section__story_tasks">
                    {children.map(x => <TaskTreeNode key={x.task.id} store={store} node={x} place={place} list={list} searching={searching} />)}
                    {showsClosed && store.closedTree(task.id).map(x => <TaskTreeNode key={x.task.id} store={store} node={x} place={place} list={list} />)}
                    {closedCount > 0 && (
                        <Clickable onClick={() => store.toggleShowClosed(place, task.id)}>
                            <button className="team_section__more" aria-expanded={showsClosed} data-testid={`story-closed-${task.id}`}>
                                {showsClosed ? t("team_board_hide_closed") : t("team_board_show_closed").replace("{n}", String(closedCount))}
                            </button>
                        </Clickable>
                    )}
                </div>
            )}
        </div>
    );
});

const TaskRow = observer(function TaskRow(props: { store: TeamSectionStore; task: TeamTaskData; list?: ListKind; holderFirst?: boolean; by?: string; itemHeld?: "held" | "blocked" | "queued" | null; collapsed?: boolean }) {
    const { store, task, list, holderFirst, by, itemHeld, collapsed } = props;
    // In Open, a holder's active task stands out: strongly while the holder works on it, weakly while idle.
    // Computed per row: a member's state change redraws only the rows whose own value changes.
    const active = useMemo(() => computed(() => list === "open" ? store.activeTaskStates.get(task.id) : undefined), [store, task, list]).get();
    const mod = task.closed ? " team_section__row--closed" : collapsed ? " team_section__row--collapsed"
        : active ? ` team_section__row--${active}` : "";
    return (
        <Clickable onClick={() => store.showTask(task.id)}>
            <button className={`team_section__row${mod}`} data-testid={`task-row-${task.id}`}>
                {task.unread_comments > 0 && (
                    <span className="team_section__unread" title={t("team_board_unread").replace("{n}", String(task.unread_comments))}
                          data-testid={`task-unread-${task.id}`}>{task.unread_comments > 99 ? "99+" : task.unread_comments}</span>
                )}
                {holderFirst && task.holder && <span className="team_section__tag team_section__tag--muted team_section__tag--holder" data-testid={`task-holder-${task.id}`}>{partyName(store.team!, task.holder)}</span>}
                {by && <span className="team_section__tag team_section__tag--muted team_section__tag--holder" data-testid={`task-holder-${task.id}`}>{partyName(store.team!, by)}</span>}
                <span className="team_section__row_title">{taskTitle(task)}</span>
                {!!task.tags?.length && <RowTags taskId={task.id} tags={task.tags} />}
                {list === "open" && task.holder && !task.closed && <span className="team_section__tag team_section__tag--muted team_section__tag--holder">{partyName(store.team!, task.holder)}</span>}
                {itemHeld && <span className="team_section__tag team_section__tag--muted" data-testid={`task-item-held-${task.id}`}>{t(`team_doer_state_${itemHeld}`)}</span>}
                {task.paused && !task.closed && <span className="team_section__tag team_section__tag--paused" title={task.paused} data-testid={`task-paused-${task.id}`}>{t("team_board_paused_tag")}</span>}
                {task.delivered && !task.closed && <span className="team_section__tag">{t("team_task_delivered")}</span>}
                {list !== "closed" && task.closed && <span className="team_section__tag team_section__tag--muted">{t("team_task_closed")}</span>}
                <span className="team_section__row_id">#{task.id}</span>
            </button>
        </Clickable>
    );
});

// A member's card: state, active task, and the other held tasks behind "+N held".
const Member = observer(function Member(props: { store: TeamSectionStore; card: MemberCard }) {
    const { store, card } = props;
    const { member, active, held } = card;
    const expanded = store.isExpanded(member.member_id);
    const cardPlace = `card:${member.member_id}`;
    const note = store.note(member.member_id);
    return (
        <div className={`team_section__member${member.on ? "" : " team_section__member--off"}`} data-testid={`board-member-${member.name}`}>
            <div className="team_section__member_head">
                <span className={`member_dot member_dot--${memberState(member)}`} />
                <span className="team_section__member_name">{member.name}</span>
                <MemberState member={member} className="team_section__member_state" />
            </div>
            {note && (
                <Clickable onClick={() => store.showNote(member.member_id)}>
                    <button className="team_section__note" data-testid={`board-note-${member.name}`}>{notePreview(note)}</button>
                </Clickable>
            )}
            {active
                ? <TaskTreeNode store={store} node={{ task: active, children: [] }} place={cardPlace} />
                : <div className="team_section__no_task">{t("team_board_no_task")}</div>}
            {held.length > 0 && (
                <Clickable onClick={() => store.toggleMember(member.member_id)}>
                    <button className="team_section__more" aria-expanded={expanded}>
                        {t("team_board_held").replace("{n}", String(held.length))}
                    </button>
                </Clickable>
            )}
            {expanded && held.map(x => <TaskTreeNode key={x.id} store={store} node={{ task: x, children: [] }} place={cardPlace} />)}
        </div>
    );
});

// A member's full state note, opened from its preview on the member's card.
const NoteDialog = observer(function NoteDialog(props: { store: TeamSectionStore }) {
    const { store } = props;
    const member = store.noteMember;
    if (!member) return null;
    return (
        <Dialog title={t("team_board_note_title").replace("{name}", member.name)} onClose={() => store.showNote(null)}>
            <div className="team_section__note_full" data-testid="board-note-full">{store.note(member.member_id)}</div>
        </Dialog>
    );
});
