import { OverlaySelect } from "@/components/OverlaySelect";
import React, { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { VaultBrowser } from "@/components/VaultBrowser";
import { useKeyboardOverlap } from "@/components/toolkit/VirtualKeyboard/overlay";
import { useAction } from "@/components/toolkit/InputProvider";
import { runInAction } from "mobx";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { SubmitReviewDialog } from "./SubmitReviewDialog";
import { ReviewSplitLayout } from "./c.ReviewSplitLayout";
import { Accordion } from "@/components/toolkit/Accordion";
import { CollapseAllButton } from "@/components/toolkit/CollapseAllButton";
import { Tabs } from "@/components/toolkit/Tabs";
import { isTouchDevice } from "@/utils/device";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { Dialog } from "@/components/toolkit/Dialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { NavigationBar } from "@/components/toolkit/NavigationBar";
import { BranchSelect } from "@/components/BranchSelect";
import { FileAction, ReviewSectionStore } from "./store";
import type { RepositoryChangeStore } from "@/app_store/agent";
import { appStore } from "@/app_store";
import { unsavedGuard } from "@/components/toolkit/UnsavedGuard/store";
import { t, TranslationKey } from "@/i18n";
import { useFindWidgetBottom } from "@/components/toolkit/FindWidgetOffset";
import "../CodeSection/s.code_section.css";
import "./s.review_section.css";

type FileState = "approved" | "unapproved" | "rejected";

import { ImagePreview } from "@/components/toolkit/ImagePreview";
import { MdPreview } from "@/components/toolkit/MdPreview";
import { MdModeToggle } from "@/components/toolkit/MdModeToggle";
import { mdToHtml } from "@/utils/markdown";
const MonacoEditor = lazy(() => import("@/components/toolkit/MonacoEditor").then(m => ({ default: m.MonacoEditor })));

function labelToDisplay(label: string): string {
    switch (label) {
        case "index_new":      return "added";
        case "index_modified": return "modified";
        case "index_deleted":  return "deleted";
        case "index_renamed":  return "renamed";
        case "wt_modified":    return "modified";
        case "wt_deleted":     return "deleted";
        case "wt_renamed":     return "renamed";
        case "wt_new":         return "untracked";
        case "conflicted":     return "conflict";
        default:               return label;
    }
}

function primaryLabel(labels: string[]): string {
    const first = labels[0];
    return first ? labelToDisplay(first) : "";
}

// Row actions; while a request for this path is in flight the clicked action becomes
// a preloader and the other actions are hidden (slot kept so nothing shifts) until it resolves.
const FileActions = observer((props: { store: ReviewSectionStore; path: string; primary: "stage" | "unstage" }) => {
    const { store, path, primary } = props;
    const pending: FileAction | undefined = store.pendingFileActions.get(path);
    const spinner = (
        <span className="review_section__file_action review_section__file_action--pending">
            <span className="review_section__file_action_spinner" />
        </span>
    );
    const primaryBtn = (
        <span
            className={"review_section__file_action" + (pending ? " review_section__file_action--hidden" : "")}
            title={primary === "stage" ? "Stage" : "Unstage"}
        >
            {primary === "stage" ? "+" : "−"}
        </span>
    );
    const revertBtn = (
        <span
            className={"review_section__file_action review_section__file_action--remove" + (pending ? " review_section__file_action--hidden" : "")}
            title={t("review_ctx_revert")}
        >
            <Icon name="undo" line />
        </span>
    );
    if (pending) {
        return (
            <div className="review_section__file_actions review_section__file_actions--pending">
                {pending === "revert" ? primaryBtn : spinner}
                {pending === "revert" ? spinner : revertBtn}
            </div>
        );
    }
    return (
        <div className="review_section__file_actions">
            <Clickable stopPropagation onClick={() => primary === "stage" ? store.stageFile(path) : store.unstageFile(path)}>
                {primaryBtn}
            </Clickable>
            <Clickable stopPropagation onClick={() => store.promptRemoveFile(path)}>
                {revertBtn}
            </Clickable>
        </div>
    );
});

function formatAge(ts: number): string {
    const s = Math.max(0, Math.floor(Date.now() / 1000 - ts));
    if (s < 60) return t("review_agent_age_now");
    if (s < 3600) return `${Math.floor(s / 60)}m`;
    if (s < 86400) return `${Math.floor(s / 3600)}h`;
    return `${Math.floor(s / 86400)}d`;
}

const CHANGE_TYPE_LETTER: Record<string, string> = { added: "A", modified: "M", deleted: "D", renamed: "R", typechange: "T" };

// Files every agent reads as instructions (Claude, Codex / AGENTS.md agents, Gemini, …): flagged in Review.
const AGENT_INSTRUCTION_FILES = /(^|\/)(CLAUDE(\.local)?\.md|AGENTS(\.override)?\.md|GEMINI\.md|\.cursorrules|\.clinerules|\.windsurfrules)$|(^|\/)\.claude\/|(^|\/)\.cursor\/rules\//;

const ICON_CHECK = <svg viewBox="0 0 16 16" aria-hidden><path d="M3 8.5l3.5 3.5L13 4.5" /></svg>;
const ICON_CROSS = <svg viewBox="0 0 16 16" aria-hidden><path d="M4 4l8 8M12 4l-8 8" /></svg>;
const ICON_REVERT = <svg viewBox="0 0 16 16" aria-hidden><path d="M3 7a5 5 0 1 1 1.4 4.4M3 3v4h4" /></svg>;
const ICON_EDIT = <svg viewBox="0 0 16 16" aria-hidden><path d="M2 14l1-4 8-8 3 3-8 8zM9 4l3 3" /></svg>;

// Buttons of a file row by state (unapproved: approve + reject, only on hover on desktop; approved:
// revert; rejected: edit reason + revert, always). Reject asks for a reason first.
const FileDecision = observer((props: { store: ReviewSectionStore; sessionId: string; changeId: string | null; path: string; state: FileState; reason: string }) => {
    const { store, sessionId, changeId, path, state, reason } = props;
    const checking = store.approveBlocked(sessionId, changeId);
    const btn = (kind: string, title: string, icon: React.ReactNode, onClick: () => void) => (
        <Clickable onClick={onClick}>
            <button className={"review_section__agent_fx review_section__agent_fx--" + kind} data-testid={"review-file-" + kind} title={kind === "approve" && checking ? t("review_agent_checking") : title}
                disabled={kind === "approve" && checking} aria-label={`${title}: ${path}`}>{icon}</button>
        </Clickable>
    );
    return (
        <span className={"review_section__agent_fa" + (state === "unapproved" ? " review_section__agent_fa--hover" : "")}>
            {state === "unapproved" ? (
                <>
                    {btn("approve", t("review_agent_approve_file"), ICON_CHECK, () => store.approveFile(sessionId, changeId, path))}
                    {btn("reject", t("review_agent_reject_file"), ICON_CROSS, () => store.promptReject({ sessionId, changeId, path }))}
                </>
            ) : state === "approved" ? (
                btn("revert", t("review_agent_revert_file"), ICON_REVERT, () => store.revertDecision(sessionId, changeId, path))
            ) : (
                <>
                    {btn("edit", t("review_agent_edit_reason"), ICON_EDIT, () => store.promptReject({ sessionId, changeId, path }, reason))}
                    {btn("revert", t("review_agent_revert_file"), ICON_REVERT, () => store.revertDecision(sessionId, changeId, path))}
                </>
            )}
        </span>
    );
});

interface FileRowItem {
    path: string;
    type: string;
    added?: number;
    removed?: number;
    active: boolean;
    state: FileState;
    reason: string;
    open: () => void;
}

// File rows grouped by state (Approved, Unapproved, Rejected; empty groups hidden). The rejection
// reason is the row's tooltip.
const FILE_GROUPS: { state: FileState; key: TranslationKey }[] = [
    { state: "approved", key: "review_agent_group_approved" },
    { state: "unapproved", key: "review_agent_group_unapproved" },
    { state: "rejected", key: "review_agent_group_rejected" },
];
const FileRows = observer((props: { store: ReviewSectionStore; sessionId: string; changeId: string | null; items: FileRowItem[]; locked: boolean; taskId?: string | null }) => {
    const { store, sessionId, changeId, items, locked, taskId } = props;
    return (
        <>
            {FILE_GROUPS.map(g => ({ ...g, items: items.filter(i => i.state === g.state) })).filter(g => g.items.length > 0).map((g, zi) => (
                <div key={g.state} className={"review_section__agent_zone review_section__agent_zone--" + g.state} data-state={g.state}>
                    <div className={"review_section__agent_ghead review_section__agent_ghead--" + g.state}>{t(g.key)}{zi === 0 && taskId && <TaskLink taskId={taskId} />}</div>
                    {g.items.map(f => (
                        <div key={f.path} className={"review_section__agent_file" + (f.state === "rejected" ? " review_section__agent_file--rejected" : "")}
                            title={f.state === "rejected" && f.reason ? f.reason : undefined}>
                            <button className={"review_section__file" + (f.active ? " active" : "")} onClick={f.open}>
                                <span className={"review_section__file_status review_section__file_status--" + (f.type in CHANGE_TYPE_LETTER ? f.type : "modified")}>{CHANGE_TYPE_LETTER[f.type] ?? "M"}</span>
                                <span className="review_section__file_path" title={f.path}>{f.path}</span>
                                {(f.added ?? 0) > 0 && <span className="review_section__file_lines review_section__file_lines--added">+{f.added}</span>}
                                {(f.removed ?? 0) > 0 && <span className="review_section__file_lines review_section__file_lines--removed">−{f.removed}</span>}
                            </button>
                            {!locked && <FileDecision store={store} sessionId={sessionId} changeId={changeId} path={f.path} state={f.state} reason={f.reason} />}
                        </div>
                    ))}
                </div>
            ))}
        </>
    );
});

// A section's combined diff (its base .. last handed-in change): each file once, with line counts;
// a decision on a file applies to every change that touches it.
const TaskFiles = observer((props: { store: ReviewSectionStore; sessionId: string; files: RepositoryChangeStore[]; locked: boolean; loading: boolean; taskId?: string | null; onOpenFile?: () => void }) => {
    const { store, sessionId, files, locked, loading, taskId, onOpenFile } = props;
    const active = store.activeTaskTab;
    const items: FileRowItem[] = files.map(f => ({
        path: f.path,
        type: f.entries[0]?.type ?? "modified",
        added: f.added,
        removed: f.removed,
        active: active?.sessionId === sessionId && active.file === f.path,
        state: store.fileState(sessionId, f.path),
        reason: store.fileReason(sessionId, f.path),
        open: () => { store.openTaskFile(sessionId, f.path); onOpenFile?.(); },
    }));
    return (
        <div className="review_section__agent_files" data-testid="review-task-files">
            {files.length === 0 && <div className="review_section__agent_meta">{loading ? "…" : t("review_agent_task_no_files")}</div>}
            <FileRows store={store} sessionId={sessionId} changeId={null} items={items} locked={locked} taskId={taskId} />
        </div>
    );
});

// The task id at the right end of a change set's header: opens the task page (look: the task-id link of the Markdown).
const TaskLink = (props: { taskId: string }) => {
    const { taskId } = props;
    const open = () => {
        if (taskId === appStore.state.teamTaskId) appStore.state.showTeamTask(taskId);
        else unsavedGuard.guardLeave(() => appStore.state.showTeamTask(taskId));
    };
    return (
        <code className="review_section__task_link" data-testid="review-task-link" role="link" tabIndex={0}
            onClick={open} onKeyDown={e => { if (e.key === "Enter") open(); }}>
            {taskId}
            <svg className="review_section__task_link_icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M7 17L17 7M8 7h9v9" /></svg>
        </code>
    );
};

// Collapse all change sets, in the section header next to the branch select (Review and Team). Off with the
// vault shown: no change sets on screen then.
export const ChangeSetsCollapseButton = observer((props: { store: ReviewSectionStore }) => (
    <CollapseAllButton title={t("review_agent_collapse_all")} onClick={() => props.store.collapseAllSets()}
        disabled={appStore.state.vaultMode || props.store.expandedSessions.size === 0} testId="review-collapse-all" />
));

// Show all (withdrawn hand-ins), search and the count in the Agent changes header; shared with
// the Team section. `onOpenSection` shows the changes when the search opens while their section is closed.
export const AgentChangesControls = observer((props: { store: ReviewSectionStore; onOpenSection?: () => void }) => {
    const { store, onOpenSection } = props;
    const toggleSearch = () => {
        store.toggleChangeSearch();
        if (store.changeSearchOpen) onOpenSection?.();
    };
    return (
        <>
            {(store.withdrawnSets.length > 0 || store.showAllSets) && (
                <Clickable onClick={() => store.toggleShowAllSets()}>
                    <button
                        className={"review_section__header_toggle" + (store.showAllSets ? " active" : "")}
                        data-testid="review-show-all"
                        aria-pressed={store.showAllSets}
                        aria-label={t("review_agent_show_all")}
                        title={t("review_agent_show_all_hint")}
                    >
                        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z" /><circle cx="12" cy="12" r="3" /></svg>
                    </button>
                </Clickable>
            )}
            <Clickable onClick={toggleSearch}>
                <button
                    className={"review_section__header_toggle" + (store.changeSearchOpen ? " active" : "")}
                    data-testid="review-search-toggle"
                    aria-pressed={store.changeSearchOpen}
                    aria-label={t("review_agent_search")}
                    title={t("review_agent_search")}
                >
                    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden><circle cx="11" cy="11" r="7" /><path d="M20 20l-4-4" /></svg>
                </button>
            </Clickable>
            <span className="review_section__mode_count_slot">
                <span className="review_section__mode_count">{store.handedInCount}</span>
            </span>
        </>
    );
});

// A held Enter repeats a button's click; a header toggles once per press.
const ignoreKeyRepeat = (e: React.KeyboardEvent) => { if (e.key === "Enter" && e.repeat) e.preventDefault(); };

// Changes handed in by agent sessions, one section per session: decide per file (approve /
// reject with a reason), then Submit the session — approved changes land on the branch
// (uncommitted or as commits), rejected ones go back to the agent with the reasons.
// `sessionId` narrows the list to one delivery (the Team's task page); `onOpenFile` runs after a file
// row opened its file (the Team page then moves on to the Review).
export const AgentChanges = observer((props: { store: ReviewSectionStore; sessionId?: string; onOpenFile?: () => void; emptyText?: string; followActive?: boolean; showState?: boolean }) => {
    const { store, sessionId, onOpenFile, emptyText, followActive = true, showState = false } = props;
    // A task's pane lists its hand-ins whether they are delivered or not.
    const groups = sessionId === undefined ? store.foundSessions : store.searchSessions(store.reviewSessionOf(sessionId));
    const searching = store.changeSearchOpen && store.changeQuery.trim() !== "";
    // The active overlay's file row stays in view (overlay or file changed from anywhere).
    const listRef = React.useRef<HTMLDivElement>(null);
    const overlayKey = appStore.overlay.optionKey() + "|" + (store.activeTabPath ?? "");
    React.useEffect(() => {
        // Not in a page that isn't the Review's own list (scrolling it would move the hidden sections on a phone).
        if (followActive) listRef.current?.querySelector(".review_section__file.active")?.scrollIntoView({ block: "nearest" });
    }, [overlayKey, store.expandedSessions, store.expandedChangeIds]);
    return (
        <div className={"review_section__agent" + (store.changeSearchOpen ? " review_section__agent--search" : "")}>
            {/* Esc in the field closes the search, as a click on the magnifier does. */}
            {store.changeSearchOpen && (
                <div className="review_section__search" onKeyDown={e => {
                    if (e.key !== "Escape" || e.nativeEvent.isComposing) return;
                    e.preventDefault();
                    e.stopPropagation();
                    store.toggleChangeSearch();
                }}>
                    <TextInput
                        className="review_section__search_input"
                        testId="review-search-input"
                        placeholder={t("review_agent_search_placeholder")}
                        value={store.changeQuery}
                        onChange={v => store.setChangeQuery(v)}
                        autoFocus={store.changeSearchFocus}
                        onFocus={() => store.changeSearchFocused()}
                    />
                </div>
            )}
            {groups.length === 0 ? (
                <div className="review_section__no_changes">{searching ? t("review_agent_search_none") : emptyText ?? t("review_agent_none")}</div>
            ) : (
                <div className="review_section__file_list" ref={listRef}>
                    {groups.map(g => {
                        const counts = store.sessionCounts(g);
                        const locked = g.withdrawn;
                        const action = store.setAction(g);
                        // While its action runs a set shows its header only; the user's open / closed choice stays.
                        const running = action !== null && action !== "returned";
                        const collapsed = running || store.isSessionCollapsed(g.id);
                        const failure = store.actionFailures.get(g.id);
                        // Tree delivery > change > files; off = the delivery's files combined.
                        const tree = store.isChangeTree(g.id);
                        return (
                            <div key={g.id} className={"review_section__agent_group" + (locked ? " review_section__agent_group--locked" : "") + (collapsed ? " review_section__agent_group--collapsed" : "")}>
                                {/* The whole header toggles. The title button has no handler of its own: its click (mouse or Enter)
                                    arrives here once. Buttons beside it stop their clicks. */}
                                <div className={"review_section__agent_session" + (!collapsed || running ? " review_section__agent_session--active" : "")} onClick={() => { if (!running) store.toggleSessionCollapsed(g.id); }}>
                                    <button className="review_section__agent_title" onKeyDown={ignoreKeyRepeat}>
                                        <span className="review_section__agent_caret"><Icon name={collapsed ? "chevron-right" : "chevron-down"} line /></span>
                                        <span className="review_section__agent_desc" title={g.title}>{g.title}</span>
                                    </button>
                                    {g.closed && <span className="review_section__agent_badge review_section__agent_badge--muted">{t("review_agent_closed")}</span>}
                                    {g.busy && !running && <span className="review_section__agent_badge review_section__agent_badge--muted">{t("review_agent_working")}</span>}
                                    {action ? (
                                        <span className="review_section__agent_badge review_section__agent_badge--muted review_section__agent_badge--reworking" data-testid="review-set-action" role="status"
                                            title={t(`review_agent_${action}`) + (action === "reworking" ? `: ${t("review_agent_reworking_hint")}` : "")}>
                                            {action !== "returned"
                                                ? <span className="review_section__file_action_spinner" aria-hidden />
                                                : <Icon name="undo" className="review_section__agent_badge_icon" />}
                                            <span className="review_section__agent_badge_word">{t(`review_agent_${action}`)}</span>
                                        </span>
                                    ) : failure && (
                                        <button className="review_section__agent_badge review_section__agent_badge--failed" data-testid="review-set-failure" title={t(`review_agent_${failure.kind}_failed`)}
                                            onClick={e => { e.stopPropagation(); store.showFailure(g.id); }}><span className="review_section__agent_badge_word">{t(`review_agent_${failure.kind}_failed`)}</span><Icon name="info" /></button>
                                    )}
                                    {showState && !g.withdrawn && <span className="review_section__agent_badge review_section__agent_badge--muted" data-testid="review-delivered-badge" title={t("review_agent_delivered_hint")}>{t("review_agent_delivered")}</span>}
                                    {g.withdrawn && <span className="review_section__agent_badge review_section__agent_badge--muted" data-testid="review-withdrawn-badge" title={t("review_agent_withdrawn_hint")}>{t("review_agent_withdrawn")}</span>}
                                    {collapsed && g.count > 0 && (
                                        <span className="review_section__agent_count" title={g.lastTitle}>
                                            [{g.count}]
                                        </span>
                                    )}
                                    {!collapsed && g.changes.length > 0 && (
                                        <button
                                            className={"review_section__agent_view_toggle" + (tree ? " active" : "")}
                                            data-testid="review-by-change"
                                            title={t(tree ? "review_agent_by_files" : "review_agent_by_change")}
                                            aria-pressed={tree}
                                            onClick={e => { e.stopPropagation(); store.toggleChangeTree(g.id); }}
                                        >
                                            <svg style={{ width: "0.875rem", height: "0.875rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                                                <path d="M4 4v14a2 2 0 0 0 2 2h4" />
                                                <path d="M4 10h6" />
                                                <rect x="12" y="7" width="8" height="6" rx="1" />
                                                <rect x="12" y="16" width="8" height="6" rx="1" />
                                            </svg>
                                        </button>
                                    )}
                                    {!collapsed && !g.loaded && g.returned.length === 0 && (
                                        <span className="review_section__agent_head_spinner" role="status" aria-label={t("review_agent_loading")}>
                                            <span className="review_section__file_action_spinner" aria-hidden />
                                        </span>
                                    )}
                                </div>
                                {!collapsed && !locked && g.resetApprovals.length > 0 && (
                                    <div className="review_section__agent_notice" data-testid="review-reset-approvals">
                                        {t("review_agent_reset_approvals")}: {g.resetApprovals.map(r => r.title || t("review_agent_no_description")).join(", ")}
                                    </div>
                                )}
                                {!collapsed && !tree && g.changes.length > 0 && <TaskFiles store={store} sessionId={g.id} files={g.files} locked={locked} loading={!g.loaded} taskId={g.taskId} onOpenFile={onOpenFile} />}
                                {!collapsed && tree && g.changes.map((ch, idx) => {
                                    const status = store.returnedWithDelivery(ch) ? "rejected" : store.changeStatus(ch);
                                    const expanded = store.isChangeExpanded(ch.change_id);
                                    return (
                                        <div key={ch.change_id} className={"review_section__agent_change review_section__agent_change--" + status}>
                                            <div className="review_section__agent_row" onClick={() => store.toggleChangeExpanded(ch.change_id)}>
                                                <button className="review_section__agent_title" onKeyDown={ignoreKeyRepeat}>
                                                    <span className="review_section__agent_caret"><Icon name={expanded ? "chevron-down" : "chevron-right"} line /></span>
                                                    <span className="review_section__agent_index">{idx + 1}</span>
                                                    <span className="review_section__agent_desc">{ch.description.split("\n")[0] || t("review_agent_no_description")}</span>
                                                </button>
                                                {ch.files.some(f => AGENT_INSTRUCTION_FILES.test(f.path)) && (
                                                    <span className="review_section__agent_status review_section__agent_status--instructions" data-testid="review-instructions-flag"
                                                        title={t("review_agent_instructions_hint")}>{t("review_agent_instructions")}</span>
                                                )}
                                                {store.isChecking(ch) && (
                                                    <span className="review_section__agent_status review_section__agent_status--checking" data-testid="review-checking">
                                                        <span className="review_section__file_action_spinner" aria-hidden />{t("review_agent_checking")}
                                                    </span>
                                                )}
                                                {store.checkFailed(ch) && (
                                                    <span className="review_section__agent_status review_section__agent_status--conflict" title={t("review_agent_check_failed")}>{t("review_agent_check_failed")}</span>
                                                )}
                                                {status === "conflict" && (
                                                    <span className="review_section__agent_status review_section__agent_status--conflict" title={store.conflictText(ch)}>
                                                        {t("review_agent_status_conflict")}
                                                    </span>
                                                )}
                                                <span className="review_section__agent_meta">{ch.files.length} · {formatAge(ch.timestamp)}</span>
                                                {!locked && (
                                                    <span className="review_section__agent_tg" data-s={store.changeFileState(ch)} data-testid="review-change-toggle" onClick={e => e.stopPropagation()}>
                                                        <Clickable onClick={() => store.approveChange(ch.change_id)}>
                                                            <button className="review_section__agent_tg_cell review_section__agent_tg_cell--ok" data-testid="review-approve-change" title={store.isChecking(ch) ? t("review_agent_checking") : t("review_agent_approve_change")} disabled={store.isChecking(ch)}
                                                                aria-label={t("review_agent_approve_change")}>{ICON_CHECK}</button>
                                                        </Clickable>
                                                        <Clickable onClick={() => store.promptReject({ sessionId: g.id, changeId: ch.change_id, path: null })}>
                                                            <button className="review_section__agent_tg_cell review_section__agent_tg_cell--no" data-testid="review-reject-change" title={t("review_agent_reject_change")}
                                                                aria-label={t("review_agent_reject_change")}>{ICON_CROSS}</button>
                                                        </Clickable>
                                                    </span>
                                                )}
                                            </div>
                                            {expanded && (
                                                <div className="review_section__agent_files">
                                                    {ch.description.includes("\n") && (
                                                        <div className="review_section__agent_body">{ch.description.split("\n").slice(1).join("\n").trim()}</div>
                                                    )}
                                                    {status === "conflict" && !locked && (
                                                        <div className="review_section__agent_notice">
                                                            {!locked && (
                                                                <Clickable onClick={() => store.askAgentToFix(ch)}>
                                                                    <button className="review_section__agent_btn">{t("review_agent_ask_fix")}</button>
                                                                </Clickable>
                                                            )}
                                                        </div>
                                                    )}
                                                    <FileRows store={store} sessionId={g.id} changeId={ch.change_id} locked={locked} taskId={idx === 0 ? g.taskId : undefined}
                                                        items={ch.files.map(f => {
                                                            const d = store.decision(ch.change_id, f.path);
                                                            return {
                                                                path: f.path,
                                                                type: f.entries[0]?.type ?? "modified",
                                                                active: store.activeChangeTab?.changeId === ch.change_id && store.activeChangeTab?.file === f.path,
                                                                state: d?.decision === "reject" ? "rejected" as const : d?.decision === "approve" ? "approved" as const : "unapproved" as const,
                                                                reason: d?.reason ?? "",
                                                                open: () => { store.openChangeFile(ch.change_id, f.path); onOpenFile?.(); },
                                                            };
                                                        })} />
                                                    {!locked && (
                                                        <Clickable onClick={() => store.promptDrop(g.id, ch.change_id)}>
                                                            <button className="review_section__agent_link" data-testid="review-drop-change">{t("review_agent_drop_change")}</button>
                                                        </Clickable>
                                                    )}
                                                </div>
                                            )}
                                        </div>
                                    );
                                })}
                                {!collapsed && !locked && (
                                    <div className="review_section__agent_actions">
                                        {store.isSessionChecking(g) && <div className="review_section__agent_notice review_section__agent_notice--checking review_section__agent_notice--footer" data-testid="review-set-checking"><span className="review_section__file_action_spinner" aria-hidden />{t("review_agent_checking")}</div>}
                                        <Clickable onClick={() => store.openSubmitModal(g.id)}>
                                            <button className="review_section__submit_main" data-testid="review-submit"
                                                disabled={!g.loaded || store.submittingSession === g.id || store.isPendingSession(g.id) || (store.submittingSession !== null && store.submittingSession !== g.id)}
                                                title={store.submittingSession !== null && store.submittingSession !== g.id ? t("review_submit_hint_other_running") : [counts.land ? t("review_agent_n_land").replace("{n}", String(counts.land)) : "", counts.ret ? t("review_agent_n_return").replace("{n}", String(counts.ret)) : ""].filter(Boolean).join(" · ")}>
                                                {store.isPendingSession(g.id) ? <span className="review_section__file_action_spinner" aria-hidden /> : null}
                                                {t("review_agent_submit")}
                                            </button>
                                        </Clickable>
                                    </div>
                                )}
                            </div>
                        );
                    })}
                </div>
            )}
            {store.submitModal && <SubmitReviewDialog store={store} />}
            {store.failureShown && store.actionFailures.get(store.failureShown) && (
                <Dialog title={t(`review_agent_${store.actionFailures.get(store.failureShown)!.kind}_failed`)} onClose={() => store.showFailure(null)}>
                    <pre className="review_section__failure_text">{store.actionFailures.get(store.failureShown)!.text}</pre>
                </Dialog>
            )}
            {store.rejectTarget && (
                <Dialog title={t(store.rejectTarget.drop ? "review_agent_drop_title" : "review_agent_reject_title")} onClose={() => store.cancelReject()}>
                    <p className="confirm_dialog__message">{t(store.rejectTarget.drop
                        ? (store.rejectTarget.changeId ? "review_agent_drop_change_msg" : "review_agent_drop_all_msg")
                        : store.rejectTarget.path ? "review_agent_reject_file_msg" : store.rejectTarget.changeId ? "review_agent_reject_change_msg" : "review_agent_reject_all_msg").replace("{path}", store.rejectTarget.path ?? "")}</p>
                    <TextInput
                        isTextArea
                        autoFocus
                        className="review_section__commit_input"
                        placeholder={t("review_agent_reason_placeholder")}
                        value={store.rejectReason}
                        onChange={v => { store.rejectReason = v; }}
                    />
                    <div className="confirm_dialog__actions">
                        <Clickable onClick={() => store.cancelReject()}>
                            <button className="confirm_dialog__btn confirm_dialog__btn--cancel">{t("settings_cancel")}</button>
                        </Clickable>
                        <Clickable onClick={() => store.confirmReject()}>
                            <button className="confirm_dialog__btn confirm_dialog__btn--danger" data-testid="review-reject-confirm"
                                disabled={!store.rejectTarget.drop && !store.rejectReason.trim()}>{t(store.rejectTarget.drop ? "review_agent_drop" : "review_agent_reject")}</button>
                        </Clickable>
                    </div>
                </Dialog>
            )}
        </div>
    );
});

const IDENTITY_TEXT: Record<ReviewSectionStore["identityFor"], { desc: TranslationKey; save: TranslationKey }> = {
    commit: { desc: "review_identity_commit_desc", save: "review_save_identity_commit" },
    submit: { desc: "review_identity_submit_desc", save: "review_save_identity_submit" },
    merge: { desc: "review_identity_required_desc", save: "review_save_identity" },
};

export const ReviewSection = container((props: {
    store: ReviewSectionStore;
}) => {
    const store = props.store;
    const { loadState } = store;

    const [wordWrap, setWordWrap] = useState(false);
    const find = useFindWidgetBottom();

    // The notices stay above an open on-screen keyboard, and the list gets their height as room after its end.
    const sidebarRef = useRef<HTMLDivElement>(null);
    useKeyboardOverlap(sidebarRef);
    const [notices, noticesRef] = useState<HTMLDivElement | null>(null);
    useEffect(() => {
        if (!notices) return;
        const observer = new ResizeObserver(() => sidebarRef.current?.style.setProperty("--notices-room",
            notices.offsetHeight ? `calc(${notices.offsetHeight}px + max(3rem, var(--vkb-overlap, 0px)))` : "0px"));
        observer.observe(notices);
        return () => observer.disconnect();
    }, [notices]);

    const showFileContextMenu = useCallback((path: string, kind: "staged" | "unstaged" | "untracked" | "conflict", x: number, y: number) => {
        const items = [];
        // Conflicted files can't be staged until all markers are resolved.
        if (kind === "staged") items.push({ title: t("review_ctx_unstage"), value: "unstage" });
        else if (kind !== "conflict") items.push({ title: t("review_ctx_stage"), value: "stage" });
        items.push({ title: t("review_ctx_revert"), value: "revert" });
        store.contextMenuStore.show(x, y, items, (value: string) => {
            if (value === "stage") store.stageFile(path);
            else if (value === "unstage") store.unstageFile(path);
            else if (value === "revert") store.revertFile(path);
        });
    }, [store]);

    useAction('reviewsection', 'close-tab',        () => { if (store.activeTabPath) store.closeTab(store.activeTabPath); }, [store]);
    useAction('reviewsection', 'prev-tab',         () => store.navigateTab(-1), [store]);
    useAction('reviewsection', 'next-tab',         () => store.navigateTab(1), [store]);
    useAction('reviewsection', 'move-tab-left',    () => store.moveActiveTab(-1), [store]);
    useAction('reviewsection', 'move-tab-right',   () => store.moveActiveTab(1), [store]);
    useAction('reviewsection', 'close-other-tabs', () => store.closeAllTabsExceptActive(), [store]);
    useAction('reviewsection', 'save-file',        () => { if (appStore.state.vaultMode ? store.vaultEditable : store.activeEditable) store.saveActive(); }, [store]);

    if (loadState === "no-git" && !appStore.state.vaultMode) {
        return (
            <div className="review_section review_section--centered" data-input-component="reviewsection" data-input-focus="click">
                <div className="review_section__empty_icon"><Icon name="branch" line /></div>
                <div className="review_section__empty_title">{t("review_no_git")}</div>
                <div className="review_section__empty_desc">
                    {store.projectName
                        ? t("review_no_git_desc").replace("{name}", store.projectName)
                        : t("review_no_git_desc_generic")}
                </div>
            </div>
        );
    }

    // loadState === "idle" | "loading" | "loaded"
    // A managed repository still loading its changes after open: nothing to review or act on yet.
    const isLoading = loadState === "idle" || loadState === "loading" || !appStore.git.changesKnown;

    const branchSelect = <BranchSelect />;
    // The vault is selected in BranchSelect: its file browser instead of the changes.
    const vaultMode = appStore.state.vaultMode;

    // The working tree: commit box + changed files (the Changes section).
    const changesContent = (
        <>
            {store.canCommit && (
                <div className="review_section__commit_area">
                    {store.isMerging && (
                        <div className="review_section__merge_hint">{t("review_merge_in_progress")}</div>
                    )}
                    <TextInput
                        isTextArea
                        className="review_section__commit_input"
                        placeholder={t("review_commit_placeholder")}
                        value={store.commitMessage}
                        onChange={v => { store.commitMessage = v; }}
                        onEnter={() => store.commit()}
                    />
                    {store.commitError && (
                        <div className="review_section__commit_error">{store.commitError}</div>
                    )}
                    <Clickable onClick={() => store.commit()}>
                        <button
                            className="review_section__commit_btn"
                            disabled={store.isCommitting || (!store.commitMessage.trim() && !store.isMerging)}
                        >
                            {store.isCommitting ? t("review_committing") : (store.isMerging ? t("review_commit_merge_btn") : t("review_commit_btn"))}
                        </button>
                    </Clickable>
                </div>
            )}

            {store.totalChanges === 0 && !store.canCommit ? (
                <div className="review_section__no_changes">{t("review_no_changes")}</div>
            ) : (
                <div className="review_section__file_list">
                    {store.conflictEntries.length > 0 && (
                        <div className="review_section__group">
                            <div className="review_section__group_header">
                                <span className="review_section__group_label">{t("review_conflicts")}</span>
                            </div>
                            {store.conflictEntries.map(entry => (
                                <Clickable key={entry.path} onClick={() => store.selectFile(entry.path)}>
                                    <button
                                        className={"review_section__file" + (store.selectedFilePath === entry.path ? " active" : "")}
                                        onContextMenu={(e) => { e.preventDefault(); showFileContextMenu(entry.path, "conflict", e.clientX, e.clientY); }}
                                    >
                                        <span className="review_section__file_status review_section__file_status--conflicted">
                                            {t("review_conflict_label")}
                                        </span>
                                        <span className="review_section__file_path" title={entry.path}>{entry.path}</span>
                                    </button>
                                </Clickable>
                            ))}
                        </div>
                    )}

                    {store.resolvedConflictEntries.length > 0 && (
                        <div className="review_section__group">
                            <div className="review_section__group_header">
                                <span className="review_section__group_label">{t("review_resolved")}</span>
                            </div>
                            {store.resolvedConflictEntries.map(entry => (
                                <Clickable key={entry.path} onClick={() => store.selectFile(entry.path)}>
                                    <button
                                        className={"review_section__file" + (store.selectedFilePath === entry.path ? " active" : "")}
                                    >
                                        <span className="review_section__file_status review_section__file_status--resolved">
                                            {t("review_resolved_label")}
                                        </span>
                                        <span className="review_section__file_path" title={entry.path}>{entry.path}</span>
                                    </button>
                                </Clickable>
                            ))}
                        </div>
                    )}

                    {store.stagedEntries.length > 0 && (
                        <div className="review_section__group">
                            <div className="review_section__group_header">
                                <span className="review_section__group_label">{t("review_staged")}</span>
                                <Clickable onClick={() => store.unstageEntries(store.stagedEntries.map(e => e.path))}>
                                    <button className="review_section__group_action" title="Unstage all">−</button>
                                </Clickable>
                            </div>
                            {store.stagedEntries.map(entry => {
                                const label = primaryLabel(entry.labels.filter(l => l.startsWith("index_")));
                                return (
                                <Clickable key={entry.path} onClick={() => store.selectFile(entry.path)}>
                                    <button
                                        className={"review_section__file" + (store.selectedFilePath === entry.path ? " active" : "")}
                                        onContextMenu={(e) => { e.preventDefault(); showFileContextMenu(entry.path, "staged", e.clientX, e.clientY); }}
                                    >
                                        <span className={"review_section__file_status" + (label === "deleted" ? " review_section__file_status--deleted" : " review_section__file_status--staged")}>
                                            {label}
                                        </span>
                                        <span className="review_section__file_path" title={entry.path}>{entry.path}</span>
                                        <FileActions store={store} path={entry.path} primary="unstage" />
                                    </button>
                                </Clickable>
                                );
                            })}
                        </div>
                    )}

                    {store.unstagedEntries.length > 0 && (
                        <div className="review_section__group">
                            <div className="review_section__group_header">
                                <span className="review_section__group_label">{t("review_unstaged")}</span>
                                <div className="review_section__group_header_actions">
                                    <Clickable onClick={() => store.stageEntries(store.unstagedEntries.map(e => e.path))}>
                                        <button className="review_section__group_action" title="Stage all">+</button>
                                    </Clickable>
                                    <Clickable onClick={() => store.promptRevertGroup(store.unstagedEntries.map(e => e.path))}>
                                        <button className="review_section__group_action" title={t("review_revert_all")}><Icon name="undo" line /></button>
                                    </Clickable>
                                </div>
                            </div>
                            {store.unstagedEntries.map(entry => {
                                const label = primaryLabel(entry.labels.filter(l => l.startsWith("wt_") && l !== "wt_new"));
                                return (
                                <Clickable key={entry.path} onClick={() => store.selectFile(entry.path)}>
                                    <button
                                        className={"review_section__file" + (store.selectedFilePath === entry.path ? " active" : "")}
                                        onContextMenu={(e) => { e.preventDefault(); showFileContextMenu(entry.path, "unstaged", e.clientX, e.clientY); }}
                                    >
                                        <span className={"review_section__file_status" + (label === "deleted" ? " review_section__file_status--deleted" : " review_section__file_status--unstaged")}>
                                            {label}
                                        </span>
                                        <span className="review_section__file_path" title={entry.path}>{entry.path}</span>
                                        <FileActions store={store} path={entry.path} primary="stage" />
                                    </button>
                                </Clickable>
                                );
                            })}
                        </div>
                    )}

                    {store.untrackedEntries.length > 0 && (
                        <div className="review_section__group">
                            <div className="review_section__group_header">
                                <span className="review_section__group_label">{t("review_untracked")}</span>
                                <div className="review_section__group_header_actions">
                                    <Clickable onClick={() => store.stageEntries(store.untrackedEntries.map(e => e.path))}>
                                        <button className="review_section__group_action" title="Stage all">+</button>
                                    </Clickable>
                                    <Clickable onClick={() => store.promptRevertGroup(store.untrackedEntries.map(e => e.path))}>
                                        <button className="review_section__group_action" title={t("review_revert_all")}><Icon name="undo" line /></button>
                                    </Clickable>
                                </div>
                            </div>
                            {store.untrackedEntries.map(entry => (
                                <Clickable key={entry.path} onClick={() => store.selectFile(entry.path)}>
                                    <button
                                        className={"review_section__file" + (store.selectedFilePath === entry.path ? " active" : "")}
                                        onContextMenu={(e) => { e.preventDefault(); showFileContextMenu(entry.path, "untracked", e.clientX, e.clientY); }}
                                    >
                                        <span className="review_section__file_status review_section__file_status--untracked">
                                            {t("review_untracked_short")}
                                        </span>
                                        <span className="review_section__file_path" title={entry.path}>{entry.path}</span>
                                        <FileActions store={store} path={entry.path} primary="stage" />
                                    </button>
                                </Clickable>
                            ))}
                        </div>
                    )}
                </div>
            )}

        </>
    );

    const leftPane = (
        <div className="review_section__pane review_section__pane--sidebar" ref={sidebarRef}>
            {!store.isMobile && (
                <div className="review_section__pane_header">
                    {branchSelect}
                    <ChangeSetsCollapseButton store={store} />
                </div>
            )}

            {store.canAbort && (
                <div className="review_section__error_banner" role="alert">
                    <span className="review_section__error_banner_icon"><Icon name="warning" line /></span>
                    <div className="review_section__error_banner_msg">
                        <div>{t("review_merge_in_progress_banner")}</div>
                        {store.pendingStashMerge && (
                            <div className="review_section__error_banner_hint">{t("review_pending_stash_merge")}</div>
                        )}
                        <Clickable onClick={() => store.abortMerge()}>
                            <button className="review_section__merge_btn" disabled={store.isRepoBusy}>
                                {store.isAborting ? t("review_aborting") : t("review_abort_merge")}
                            </button>
                        </Clickable>
                    </div>
                </div>
            )}

            {store.mergeRequired && (
                <div className="review_section__error_banner" role="alert">
                    <span className="review_section__error_banner_icon"><Icon name="warning" line /></span>
                    <div className="review_section__error_banner_msg">
                        <div className="review_section__error_banner_title">{t("review_merge_required")}</div>
                        <div>{t("review_merge_required_desc")}</div>
                        <Clickable onClick={() => store.startMerge()}>
                            <button className="review_section__merge_btn" disabled={store.isRepoBusy}>
                                {store.isPulling ? t("review_merging") : t("review_start_merge")}
                            </button>
                        </Clickable>
                    </div>
                    <Clickable stopPropagation onClick={() => store.dismissMergeRequired()}>
                        <span className="review_section__error_banner_dismiss" title={t("review_dismiss_error")}><Icon name="x" line /></span>
                    </Clickable>
                </div>
            )}

            {vaultMode ? (<>
                {store.isMobile && store.isLandscape && (
                    <div className="branch_select_row">
                        {branchSelect}
                    </div>
                )}
                <VaultBrowser
                    activePath={store.vaultFilePath}
                    onOpen={(path, isDir) => { if (!isDir) store.openVaultFile(path); }}
                />
            </>) : isLoading ? (
                <div className="review_section review_section--centered">
                    <div className="review_section__spinner" />
                </div>
            ) : <>

            {store.isMobile && store.isLandscape && (
                <div className="branch_select_row">
                    {branchSelect}
                </div>
            )}

            {store.isManaged ? (
                <div className={"review_section__mode_accordion" + (store.isMobile ? " review_section__mode_accordion--mobile" : "")}>
                    <Accordion
                        items={[
                            {
                                header: t("review_mode_changes"),
                                headerClassName: "review_section__mode_header",
                                controls: <span className="review_section__mode_count">{store.totalChanges}</span>,
                                content: store.accordionIndex === 0 ? changesContent : null,
                            },
                            {
                                header: t("review_mode_agent"),
                                headerClassName: "review_section__mode_header",
                                controls: <AgentChangesControls store={store} onOpenSection={() => store.setReviewMode("agent")} />,
                                content: store.accordionIndex === 1 ? <AgentChanges store={store} /> : null,
                            },
                        ]}
                        openIndex={store.accordionIndex}
                        onOpenChange={(i: number) => store.setAccordionIndex(i)}
                        swapWhenTwo
                        direction={store.isMobile && store.isLandscape ? "horizontal" : "vertical"}
                    />
                </div>
            ) : changesContent}

            {store.revertAllDialogOpen && (
                <ConfirmDialog focusStart="cancel"
                    title={t("review_revert_all_title")}
                    message={t("review_revert_all_confirm")}
                    confirmLabel={t("review_revert_all_btn")}
                    danger
                    onConfirm={() => store.confirmRevertAll()}
                    onCancel={() => store.cancelRevertAll()}
                />
            )}

            {store.fileToRemove && (
                <ConfirmDialog focusStart="cancel"
                    title={t("review_remove_file_title")}
                    message={t("review_remove_file_confirm").replace("{path}", store.fileToRemove)}
                    confirmLabel={t("review_remove_file_btn")}
                    danger
                    onConfirm={() => store.confirmRemoveFile()}
                    onCancel={() => store.cancelRemoveFile()}
                />
            )}
            </>}

            {/* The outcome of an action, and what it still asks for, float over the pane: in the flow they would push the list down. */}
            <div className="review_section__notices" ref={noticesRef}>
                {store.identityRequired && (
                    <div className="review_section__submit_bar review_section__identity_banner" role="status">
                        <div className="review_section__submit_text">
                            <div className="review_section__error_banner_title">{t("review_identity_required")}</div>
                            <div>{t(IDENTITY_TEXT[store.identityFor].desc)}</div>
                            <div className="review_section__identity_form">
                                <TextInput
                                    className="review_section__identity_input"
                                    placeholder={t("review_identity_name")}
                                    value={store.identityName}
                                    onChange={v => { store.identityName = v; }}
                                    onEnter={() => store.saveIdentity()}
                                />
                                <TextInput
                                    className="review_section__identity_input"
                                    placeholder={t("review_identity_email")}
                                    value={store.identityEmail}
                                    onChange={v => { store.identityEmail = v; }}
                                    onEnter={() => store.saveIdentity()}
                                />
                                <Clickable onClick={() => store.saveIdentity()}>
                                    <button
                                        className="review_section__commit_btn"
                                        disabled={store.isSavingIdentity || !store.identityName.trim() || !store.identityEmail.trim()}
                                    >
                                        {store.isSavingIdentity ? t("review_saving_identity") : t(IDENTITY_TEXT[store.identityFor].save)}
                                    </button>
                                </Clickable>
                            </div>
                        </div>
                        <Clickable stopPropagation onClick={() => store.dismissIdentity()}>
                            <span className="review_section__error_banner_dismiss" title={t("review_dismiss_error")}><Icon name="x" line /></span>
                        </Clickable>
                    </div>
                )}
                {store.operationError && (
                    <div className="review_section__error_banner" role="alert">
                        <span className="review_section__error_banner_icon"><Icon name="warning" line /></span>
                        <div className="review_section__error_banner_msg">{store.operationError}</div>
                        <Clickable stopPropagation onClick={() => store.dismissError()}>
                            <span className="review_section__error_banner_dismiss" title={t("review_dismiss_error")}><Icon name="x" line /></span>
                        </Clickable>
                    </div>
                )}
                {store.submitToast && (
                    <div className="review_section__submit_bar" role="status">
                        <span className="review_section__submit_text">{store.submitToast.text}</span>
                        <Clickable stopPropagation onClick={() => store.dismissSubmitToast()}>
                            <span className="review_section__error_banner_dismiss" title={t("review_dismiss_error")}><Icon name="x" line /></span>
                        </Clickable>
                    </div>
                )}
            </div>
        </div>
    );

    // Vault mode shows the vault file with equal sides (no diff lines), like a file without changes.
    const vaultContent = vaultMode ? store.vaultFileContent : undefined;
    const unchanged = vaultMode ? store.vaultFilePath : store.syncedFileWithNoChanges;
    const diffContent = vaultMode
        ? (vaultContent !== undefined ? { original: store.vaultSavedContent ?? vaultContent, modified: vaultContent, language: store.vaultFileLanguage } : undefined)
        : unchanged
        ? store.unchangedFileDiff
        : store.activeTabPath
            ? (store.overlayActive ? store.overlayDiff : store.diffContents.get(store.activeTabPath))
            : undefined;
    const hasDiffError = vaultMode ? false : !!unchanged
        ? store.diffErrors.has(unchanged)
        : !!store.activeTabPath && (store.overlayActive
        ? appStore.overlay.currentFileFailed(store.activeTabPath)
        : store.diffErrors.has(store.activeTabPath));
    const notInBranch = !vaultMode && store.isShownFileNotInBranch;
    const showDiff = !!diffContent && !hasDiffError && !notInBranch;
    // The file shown: a changed file's tab, or a synced file that has no changes (no tab then).
    const shownPath = unchanged ?? store.activeTabPath;
    // Markdown files can show a rendered preview of the new (modified / overlay) side instead of the diff.
    const isMarkdown = showDiff && diffContent?.language === "markdown" && !(!vaultMode && store.shownIsImage);
    const mdPreviewVisible = isMarkdown && store.mdPreviewActive;
    const mdPreviewSource = unchanged ? (diffContent?.modified ?? "") : store.modifiedValue;

    const diffModifiers = [
        {
            icon: 'wrap' as const,
            title: wordWrap ? 'Disable word wrap' : 'Enable word wrap',
            active: wordWrap,
            onClick: () => setWordWrap(v => !v),
        },
    ];

    const rightPaneRef = useRef<HTMLDivElement>(null);
    useKeyboardOverlap(rightPaneRef);

    const rightPane = (
        // Keyed as in the Code section: `rr-block` is never added to or removed from a live pane.
        <div ref={rightPaneRef} key={vaultMode ? "blocked" : "recorded"} className={"review_section__pane" + (vaultMode ? " rr-block" : "")}>
            <Tabs
                leftSlot={!store.isMobile ? <NavigationBar /> : undefined}
                tabs={vaultMode ? store.vaultTabs : store.openTabs}
                activeTabPath={vaultMode ? store.vaultFilePath : store.activeTabPath}
                onTabChange={(path) => { if (!vaultMode) store.setActiveTab(path); }}
                onTabClose={(path) => vaultMode ? store.closeVaultFile() : store.closeTab(path)}
                onTabCloseAll={() => vaultMode ? store.closeVaultFile() : store.closeAllTabs()}
                onTabCloseOthers={(path) => { if (vaultMode) return; store.setActiveTab(path); store.closeAllTabsExceptActive(); }}
                onTabReorder={vaultMode ? undefined : (from, to) => store.reorderTabs(from, to)}
            >
                {vaultMode && !store.vaultFilePath && (
                    <div className="review_section__no_selection">{t("review_select_file")}</div>
                )}
                {!vaultMode && !notInBranch && store.shownIsImage && (shownPath ?? null) && (
                    <ImagePreview key={appStore.overlay.currentRev ?? ""} path={shownPath!} loader={store.imageLoader} version={store.diffContents.get(shownPath!)?.modified?.length ?? 0} />
                )}
                {!vaultMode && !store.shownIsImage && store.syncedFileWithNoChanges && !showDiff && !notInBranch && (
                    <div className="review_section__no_selection">
                        {t("review_no_changes_for_file").replace("{path}", store.syncedFileWithNoChanges)}
                    </div>
                )}
                {!vaultMode && !store.syncedFileWithNoChanges && !store.activeTabPath && (
                    <div className="review_section__no_selection">{t("review_select_file")}</div>
                )}
                {!vaultMode && !store.shownIsImage && !store.syncedFileWithNoChanges && hasDiffError && !notInBranch && (
                    <div className="review_section__no_selection">{t("review_error")}</div>
                )}
                {notInBranch && (
                    <div className="code_section__no_tabs">{t("code_file_not_in_branch")}</div>
                )}
                {mdPreviewVisible && (
                    <MdPreview
                        html={mdToHtml(mdPreviewSource)}
                        resolveImage={store.shownImageResolver}
                        fontSize={store.editorFontSize}
                        onFontSizeChange={(size) => store.setEditorFontSize(size)}
                    />
                )}
                <div style={{ display: mdPreviewVisible || (!vaultMode && store.shownIsImage) ? "none" : "contents" }}>
                <Suspense fallback={null}>
                    <MonacoEditor
                        store={store.monacoEditorStore}
                        diff={true}
                        original={unchanged && !vaultMode ? (diffContent?.modified ?? "") : (diffContent?.original ?? "")}
                        modified={unchanged ? (diffContent?.modified ?? "") : store.modifiedValue}
                        diffModifiedEditable={vaultMode ? store.vaultEditable : !unchanged && store.activeEditable}
                        onChange={(v: string) => vaultMode ? store.onVaultChange(v) : store.onModifiedChange(v)}
                        enableConflictLens={!vaultMode && !!store.activeTabPath && store.conflictEntries.some(e => e.path === store.activeTabPath)}
                        getConflicts={() => store.getActiveConflicts()}
                        stashConflict={store.stashConflict}
                        saveNow={() => store.saveActive()}
                        language={diffContent?.language ?? "plaintext"}
                        viewStateKey={shownPath ? `${vaultMode ? "vault" : "diff"}:${shownPath}` : undefined}
                        valueReady={showDiff}
                        scrollSyncKey={shownPath ?? undefined}
                        scrollSyncSection="review"
                        disableContextMenu={isTouchDevice()}
                        disableSelection={isTouchDevice()}
                        fontSize={store.editorFontSize}
                        onFontSizeChange={(size) => store.setEditorFontSize(size)}
                        hidden={!showDiff || (!vaultMode && store.shownIsImage) || mdPreviewVisible}
                        modifiers={diffModifiers}
                        wordWrap={wordWrap}
                    />
                </Suspense>
                </div>
            </Tabs>
            <div className={"review_section__float" + (find.bottom ? " review_section__float--find" : "")} ref={find.ref} style={find.style}>
            {isMarkdown && (
                <div className="md_mode_overlay">
                    <MdModeToggle
                        previewActive={store.mdPreviewActive}
                        onRaw={() => runInAction(() => { store.mdPreviewActive = false; })}
                        onPreview={() => runInAction(() => { store.mdPreviewActive = true; })}
                    />
                </div>
            )}
            {(vaultMode ? store.vaultEditable && store.isVaultDirty : store.activeEditable && store.isActiveDirty) && (
                <div className="review_section__save_overlay">
                    <Clickable onClick={() => !(vaultMode ? store.isSavingVault : store.isSavingReview) && store.saveActive()}>
                        <button
                            className="review_section__save_btn"
                            disabled={vaultMode ? store.isSavingVault : store.isSavingReview}
                        >
                            {(vaultMode ? store.isSavingVault : store.isSavingReview) ? <span className="review_section__save_spinner" /> : t("review_save")}
                        </button>
                    </Clickable>
                </div>
            )}
            {!vaultMode && (store.activeTabPath ?? store.syncedFileWithNoChanges) && (
                <OverlaySelect path={store.activeTabPath ?? store.syncedFileWithNoChanges} />
            )}
            </div>
            {!vaultMode && store.activeTabPath && (
                <button
                    className={"vkb_float_btn review_section__context_btn" + (store.monacoEditorStore.vkbBarClosed ? " vkb_float_btn--above_bar" : "") + (appStore.state.isContextFile(store.activeTabPath) ? " review_section__context_btn--active" : "")}
                    onClick={() => appStore.state.toggleContextFile(store.activeTabPath!)}
                    title={appStore.state.isContextFile(store.activeTabPath) ? "Remove from agent context" : "Add to agent context"}
                >@</button>
            )}
        </div>
    );

    if (store.isMobile) {
        const editToggle = store.activeCanEdit ? (
            <Clickable onClick={() => store.toggleEditMode()}>
                <button
                    className={"review_section__refresh_btn" + (store.activeInEditMode ? " review_section__refresh_btn--active" : "")}
                    title={store.activeInEditMode ? t("review_done_editing") : t("review_edit")}
                    aria-label={store.activeInEditMode ? t("review_done_editing") : t("review_edit")}
                ><Icon name="edit" /></button>
            </Clickable>
        ) : null;

        const diffControls = (
            <>
                {(vaultMode ? store.vaultFilePath : store.activeTabPath) && store.mobileAccordionIndex === 1 && (
                    <span className="review_section__active_path">{vaultMode ? store.vaultFilePath : store.activeTabPath}</span>
                )}
                {editToggle}
            </>
        );

        const mobileItems = [
            { header: t(vaultMode ? "code_pane_explorer" : "review_changes"), content: leftPane, controls: <ChangeSetsCollapseButton store={store} />, headerSlot: !store.isLandscape && store.mobileAccordionIndex === 0 ? branchSelect : null,
              headerClassName: !store.isLandscape && store.mobileAccordionIndex === 0 ? "branch_select_header" : undefined },
            { header: t("code_pane_diff"), content: rightPane, controls: diffControls },
        ];

        return (
            <div className="review_section" data-input-component="reviewsection" data-input-focus="click">
                <Accordion
                    items={mobileItems}
                    openIndex={store.mobileAccordionIndex}
                    onOpenChange={(i: number) => runInAction(() => { store.mobileAccordionIndex = i; })}
                    direction={store.isLandscape ? "horizontal" : "vertical"}
                    collapsedAtBottom={appStore.settings.accordionCollapsedBottom}
                />
                <ContextMenu store={store.contextMenuStore} options={store.contextMenuStore.options ?? []} />
            </div>
        );
    }

    return (
        <div className="review_section" data-input-component="reviewsection" data-input-focus="click">
            <ReviewSplitLayout store={store} leftPane={leftPane} rightPane={rightPane} />
            <ContextMenu store={store.contextMenuStore} options={store.contextMenuStore.options ?? []} />
        </div>
    );
}, ReviewSectionStore);
