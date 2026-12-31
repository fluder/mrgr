import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { AgentPaneStore, clampOverlayWidth } from "../store";
import { t } from "@/i18n";
import { SWIPE_GUARD_CLASS, useSwipe } from "@/utils/swipe";
import type { BudgetLineData } from "@/app_store/agent/BudgetLine.generated";
import { budgetToday, formatTokens, formatTokensExact, isCurrentDay, isEstimated, splitTokens } from "./usage";
import { BudgetBar } from "./BudgetBar";
import { MemberState } from "./c.MemberState";
import { memberState, waitsOnPause } from "./member";
import "./s.team.css";

// The team list on the left of the agent pane: the project's team, like a messenger's contacts.
// Drag handle on the overlay list's right edge (narrow layout; the split has its own sash).
function OverlayResizeHandle(props: { store: AgentPaneStore }) {
    const { store } = props;
    const drag = React.useRef<{ startX: number; startWidth: number } | null>(null);
    const [dragging, setDragging] = React.useState(false);
    const onDown = (e: React.PointerEvent<HTMLDivElement>) => {
        e.preventDefault();
        e.currentTarget.setPointerCapture(e.pointerId);
        drag.current = { startX: e.clientX, startWidth: store.overlayListWidth };
        setDragging(true);
    };
    const onMove = (e: React.PointerEvent<HTMLDivElement>) => {
        if (!drag.current) return;
        const width = drag.current.startWidth + e.clientX - drag.current.startX;
        store.setTeamListWidth(clampOverlayWidth(width, store.layoutWidth));
    };
    const onUp = () => { drag.current = null; setDragging(false); store.commitTeamListWidth(); };
    return (
        <div className={"team_sidebar__resize " + SWIPE_GUARD_CLASS + (dragging ? " team_sidebar__resize--active" : "")}
             data-testid="team-sidebar-resize"
             onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp} />
    );
}

// One of a member's two counters today: a thin bar of its share of the team's limit when one is set, else "c 2.4M".
function MemberCounter(props: { mark: string; used: number; line: BudgetLineData | null; testId: string }) {
    const { mark, used, line } = props;
    if (!line || line.limit <= 0)
        return <span className="team_sidebar__counter" data-testid={props.testId}>{mark} {formatTokens(used)}</span>;
    const pct = Math.min(100, (used / line.limit) * 100);
    return (
        <span className={`team_sidebar__minibar budget_bar--${line.state}`} data-testid={props.testId}>
            <span className="budget_bar__fill" style={{ width: `${pct}%` }} />
        </span>
    );
}

// The list stays in the DOM once built and is only hidden. It is built when first opened, or before that
// once the team has loaded: when the browser is idle, or without requestIdleCallback after a short delay.
export const TeamSidebar = observer(function TeamSidebar(props: { store: AgentPaneStore }) {
    const { store } = props;
    const open = store.teamListOpen;
    const [built, setBuilt] = React.useState(open);
    if (open && !built) setBuilt(true);
    const buildWhenIdle = !built && !open && store.hasTeam;
    React.useEffect(() => {
        if (!buildWhenIdle) return;
        if (!("requestIdleCallback" in globalThis)) {
            const timer = setTimeout(() => setBuilt(true), 1500);
            return () => clearTimeout(timer);
        }
        const handle = window.requestIdleCallback(() => setBuilt(true), { timeout: 2000 });
        return () => window.cancelIdleCallback(handle);
    }, [buildWhenIdle]);
    return built || open ? <TeamList store={store} /> : null;
});

const TeamList = observer(function TeamList(props: { store: AgentPaneStore }) {
    const { store } = props;
    const rendered = React.useRef<React.ReactElement | null>(null);
    // Swipe left on the overlay list closes it (narrow layout only; a no-op beside the chat in the split).
    // Vertical scrolling of the list and the resize handle (swipe guard) are left alone by the helper.
    const swipe = useSwipe(() => store.closeTeamListOnPhone(), () => {});
    const open = store.teamListOpen;
    // Closed: hand back the last render and read only the open flag, so team changes redraw nothing.
    if (!open && rendered.current) return rendered.current;
    const team = store.team;
    // Today's meters per member; none when the backend's day is stale (no turn yet today).
    const usageToday = team?.usage && isCurrentDay(team.usage.day) ? team.usage.by_member : {};
    const { cached: budgetCached, nonCached: budgetNonCached } = budgetToday(team?.budget);
    // In the split the pane sets the width (closed: see s.team.css).
    const width = store.narrowLayout ? store.overlayListWidth : undefined;
    const list = (
        <div className="team_sidebar" data-testid="team-sidebar" {...swipe} style={{ width }}>
            {store.narrowLayout && <OverlayResizeHandle store={store} />}
            {/* The whole header collapses the panel; the arrow is its visual cue, the action buttons stop the click. */}
            <Clickable onClick={() => store.toggleTeamList()}>
                <div className="team_sidebar__header" data-testid="team-sidebar-header">
                    <button className="team_sidebar__collapse" title={t("team_collapse")}><Icon name="chevron-left" line /></button>
                    <span className="team_sidebar__title">{store.hasTeam ? team!.team_name || t("team_title") : t("team_title")}</span>
                    {store.hasTeam && (
                        <Clickable stopPropagation onClick={() => store.setUsageOpen(true)}>
                            <button className="team_sidebar__settings" title={t("team_usage")} data-testid="team-usage-btn"><Icon name="sum" /></button>
                        </Clickable>
                    )}
                    {store.hasTeam && (
                        <Clickable stopPropagation onClick={() => store.setTeamDialogOpen(true)}>
                            <button className="team_sidebar__settings" title={t("team_settings")} data-testid="team-settings-btn"><Icon name="gear" /></button>
                        </Clickable>
                    )}
                </div>
            </Clickable>
            {store.hasTeam && (budgetCached || budgetNonCached) && (
                <Clickable onClick={() => store.setUsageOpen(true)}>
                    <div className="team_sidebar__budget">
                        {budgetCached && <BudgetBar label={t("team_budget_cached")} line={budgetCached} testId="sidebar-budget-team-cached" />}
                        {budgetNonCached && <BudgetBar label={t("team_budget_non_cached")} line={budgetNonCached} testId="sidebar-budget-team-non-cached" />}
                    </div>
                </Clickable>
            )}
            {!store.hasTeam ? (
                <div className="team_sidebar__empty">
                    <div className="team_sidebar__empty_text">{t("team_no_team")}</div>
                    <Clickable onClick={() => store.setUpTeam()}>
                        <button className="team_sidebar__setup_btn" data-testid="team-setup-btn">{t("team_setup")}</button>
                    </Clickable>
                </div>
            ) : (
                <div className="team_sidebar__list">
                    {store.teamMembers.map(m => {
                        const active = store.activeMemberId === m.member_id;
                        const today = usageToday[m.member_id]?.today;
                        const split = today ? splitTokens(today) : null;
                        const paused = store.pausedCount(m.member_id);
                        const task = m.on && m.active_task ? ` · #${m.active_task}` : "";
                        const queue = (team?.queue ?? []).filter(i => i.member === m.member_id && (i.state === "running" || i.state === "queued" || i.state === "held") && !waitsOnPause(i.state, team!.tasks.find(x => x.id === i.task)));
                        return (
                            <React.Fragment key={m.member_id}>
                            <Clickable onClick={() => store.openMemberTab(m.member_id, true)}>
                                <button
                                    className={`team_sidebar__member${active ? " team_sidebar__member--active" : ""}${m.on ? "" : " team_sidebar__member--off"}`}
                                    data-testid={`team-member-${m.name}`}
                                    title={m.error ?? undefined}
                                >
                                    <span className={`member_dot member_dot--${memberState(m)}`} />
                                    <span className="team_sidebar__member_main">
                                        <span className="team_sidebar__member_name" title={m.name}>{m.name}</span>
                                        <MemberState member={m} className="team_sidebar__member_state" suffix={task} paused={() => !store.teamListOpen} />
                                    </span>
                                    {today && today.total > 0 && (
                                        <span className="team_sidebar__tokens" data-testid={`team-tokens-${m.name}`}
                                              title={t("team_usage_today_hint").replace("{cached}", formatTokensExact(split!.cached))
                                                  .replace("{non_cached}", formatTokensExact(split!.nonCached)).replace("{turns}", String(today.turns))}>
                                            <MemberCounter mark="c" used={split!.cached} line={budgetCached} testId={`team-tokens-cached-${m.name}`} />
                                            {/* estimated turns count as non-cached: their "~" goes there */}
                                            <MemberCounter mark={isEstimated(today) ? "~n" : "n"} used={split!.nonCached} line={budgetNonCached} testId={`team-tokens-non-cached-${m.name}`} />
                                        </span>
                                    )}
                                    {m.unread > 0 && <span className="team_sidebar__badge" title={t("team_unread")}>{m.unread}</span>}
                                    {paused > 0 && (
                                        <span className="team_sidebar__paused" title={t("team_paused_hint")} data-testid={`team-paused-${m.name}`}><Icon name="pause" /> {paused}</span>
                                    )}
                                    {m.inbox > 0 && <span className="team_sidebar__inbox" title={t("team_inbox")}><Icon name="mail" /> {m.inbox}</span>}
                                </button>
                            </Clickable>
                            {queue.length > 0 && (
                                <div className="team_sidebar__queue" data-testid={`team-queue-${m.name}`} title={t("team_queue")}>
                                    {[...queue].sort((a, b) => Number(b.state === "running") - Number(a.state === "running") || Number(a.state === "held") - Number(b.state === "held")).map(i => {
                                        // Both show one line or a tooltip: a long instruction only costs layout.
                                        const text = i.instruction.length > 200 ? `${i.instruction.slice(0, 200)}…` : i.instruction;
                                        return (
                                        <Clickable key={i.id} onClick={() => store.openDoerItem(m.member_id, i.id)}>
                                        <button className={`team_sidebar__queue_item team_sidebar__queue_item--${i.state}${store.activeMemberId === m.member_id && store.memberDoerItem(m.member_id)?.id === i.id && store.memberView(m.member_id) === "doer" ? " team_sidebar__queue_item--picked" : ""}`} title={text} data-testid={`team-queue-item-${i.id}`}>
                                            <span className="team_sidebar__queue_mark">{i.state === "running" ? <Icon name="play" /> : i.state === "held" ? (i.blocked ? "?" : <Icon name="pause" />) : "·"}</span>
                                            <span className="team_sidebar__queue_task">#{i.task}</span>
                                            {i.priority !== 0 && <span className="team_sidebar__queue_flag" title={t("team_item_priority").replace("{n}", String(i.priority))}>p{i.priority}</span>}
                                            {i.jump && <span className="team_sidebar__queue_flag team_sidebar__queue_flag--next">{t("team_item_next")}</span>}
                                            {i.interrupted_at && i.state === "queued" && <span className="team_sidebar__queue_flag"><Icon name="reset" /></span>}
                                            <span className="team_sidebar__queue_text">{text}</span>
                                        </button>
                                        </Clickable>
                                        );
                                    })}
                                </div>
                            )}
                            </React.Fragment>
                        );
                    })}
                    {store.teamMembers.length === 0 && <div className="team_sidebar__empty_text">{t("team_no_members")}</div>}
                </div>
            )}
        </div>
    );
    // The kept copy is the hidden one: out of reach of Tab, pointer and screen readers, scroll place kept.
    rendered.current = React.cloneElement(list, { className: "team_sidebar team_sidebar--closed" });
    return open ? list : rendered.current;
});
