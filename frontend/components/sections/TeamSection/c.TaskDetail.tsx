import React from "react";
import { observer } from "mobx-react-lite";
import { Markdown } from "@/components/toolkit/Markdown";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import type { ProjectTeamStore } from "@/app_store/agent";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import { t } from "@/i18n";
import { formatWhen, useMinuteClock } from "@/utils/relative_time";
import { appStore } from "@/app_store";
import { partyName, taskTitle } from "./store";
import { TaskHistory } from "./c.TaskHistory";
import { taskHistoryStore } from "./task_history_store";
import { taskTextsStore } from "./task_texts_store";
import { TaskEditStore } from "./task_edit_store";
import { TaskTextEditor } from "./c.TaskTextEditor";
import { DescriptionBlock } from "./c.DescriptionBlock";
import { TaskTags } from "./c.TaskTags";
import { TextInput } from "@/components/toolkit/TextInput";
import { Dialog } from "@/components/toolkit/Dialog";
import { SelectInput } from "@/components/toolkit/SelectInput";

function taskState(task: TeamTaskData): string {
    if (task.closed) return t("team_task_closed");
    if (task.paused) return t("team_task_paused");
    if (task.delivered) return t("team_task_delivered");
    if (task.holder) return t("team_task_in_progress");
    return t("team_task_open");
}

// One task: facts, history and discussion, and the user's actions on it.
export const TaskDetail = observer(function TaskDetail(props: { team: ProjectTeamStore; task: TeamTaskData; onBack: () => void }) {
    const { team, task, onBack } = props;
    const name = (party: string | null | undefined) => partyName(team, party);
    const now = useMinuteClock();
    const [edit] = React.useState(() => new TaskEditStore(team, task.id));
    const [reason, setReason] = React.useState("");
    // Opening the page (or a comment arriving while it is open) marks the comments seen for this user in the backend.
    const unread = task.unread_comments;
    React.useEffect(() => {
        if (unread > 0) team.ui_mark_task_seen(task.id).catch(() => {});
    }, [team, task.id, unread]);
    useUnsavedChanges(edit.dirty || !!reason.trim());
    // A changed task arrives as a new object: its history is read again, the shown one stays meanwhile.
    React.useEffect(() => { taskHistoryStore.load(team, task); }, [team, task]);
    const historyError = taskHistoryStore.error(task);
    // A closed task comes without its long texts, an open one without the old versions of its description.
    React.useEffect(() => { taskTextsStore.load(team, task, edit.versionsOpen); }, [team, task, edit, edit.versionsOpen]);
    const { description, note: taskNote } = taskTextsStore.get(task);
    const textsError = taskTextsStore.wanted(task, edit.versionsOpen).length ? taskTextsStore.error(task) : null;
    const textsMissing = taskTextsStore.missing(task);
    // What stands below the texts and the history comes with them, so that nothing moves when they arrive.
    const textsHere = !textsMissing || !!textsError;
    const historyHere = textsHere && (taskHistoryStore.entries(task) !== null || !!historyError);
    const [confirmDrop, setConfirmDrop] = React.useState(false);
    const [lost, setLost] = React.useState<any[] | null>(null);
    const [finding, setFinding] = React.useState(false);
    const [note, setNote] = React.useState<string | null>(null);
    const findLost = async () => {
        setError(null); setFinding(true);
        try { setLost((await team.ui_lost_changes(task.id)) ?? []); }
        catch (e: any) { setError(e?.message ?? String(e)); }
        finally { setFinding(false); }
    };
    const restore = (commit: string) => run(async () => {
        setNote(await team.ui_restore_changes(task.id, [commit]));
        setLost(l => (l ?? []).filter(x => x.commit_id !== commit));
    });
    const [pausing, setPausing] = React.useState<string | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    const run = async (fn: () => Promise<any>) => {
        setError(null);
        try { await fn(); } catch (e: any) { setError(e?.message ?? String(e)); }
    };
    // Scrolling something into view (keyboard focus, the editor's caret) must end below the pinned block.
    const pinnedRef = React.useRef<HTMLDivElement>(null);
    // On a narrow or low screen CSS cuts the title to two lines; a tap (or Enter / Space) then opens and closes it.
    const titleRef = React.useRef<HTMLDivElement>(null);
    const [titleOpen, setTitleOpen] = React.useState(false);
    const [titleCut, setTitleCut] = React.useState(false);
    const toggles = titleOpen || titleCut;
    React.useEffect(() => {
        const node = pinnedRef.current;
        const scroller = node?.closest<HTMLElement>(".team_section__main");
        if (!node || !scroller) return;
        const observer = new ResizeObserver(() => {
            scroller.style.scrollPaddingTop = `${node.offsetHeight}px`;
            const title = titleRef.current;
            // An open title is never "cut": measuring it would drop the button (and its focus) on closing.
            if (title && !title.classList.contains("task_detail__title--open")) setTitleCut(title.scrollHeight > title.clientHeight);
        });
        observer.observe(node, { box: "border-box" });
        return () => { observer.disconnect(); scroller.style.scrollPaddingTop = ""; };
    }, [task.title]);
    const contextRef = { type: "task" as const, id: task.id, label: taskTitle(task) };
    const inContext = appStore.state.isContextRef(contextRef);
    const watching = task.watchers.includes("user");
    return (
        <div className="task_detail" data-testid="task-detail">
            {/* Breadcrumbs and header stay at the top of the scrolling page */}
            <div className="task_detail__top" ref={pinnedRef}>
                <div className="task_detail__crumbs">
                    <Clickable onClick={onBack}>
                        <button className="teams_settings__link"><Icon name="arrow-left" line /> {t("nav_team")}</button>
                    </Clickable>
                    <button
                        className={"task_detail__context_btn" + (inContext ? " task_detail__context_btn--active" : "")}
                        onClick={() => appStore.state.toggleContextRef(contextRef)}
                        title={inContext ? t("team_task_unshare") : t("team_task_share")}
                        data-testid="task-context-btn"
                    >@</button>
                </div>
                <div className="task_detail__head">
                    <div className="task_detail__title_row">
                        <div ref={titleRef} className={"task_detail__title" + (titleOpen ? " task_detail__title--open" : "")}
                             {...(toggles ? {
                                 role: "button", tabIndex: 0, "aria-expanded": titleOpen,
                                 onClick: () => setTitleOpen(!titleOpen),
                                 onKeyDown: (e: React.KeyboardEvent) => {
                                     if (e.key !== "Enter" && e.key !== " ") return;
                                     e.preventDefault();
                                     setTitleOpen(!titleOpen);
                                 },
                             } : {})}>{task.title || task.id}</div>
                        {task.title && (
                            <span className="task_detail__id" data-testid="task-id">
                                <span className="task_detail__id_text">{task.id}</span>
                                <CopyButton text={task.id} />
                            </span>
                        )}
                    </div>
                    <div className="task_detail__facts">
                        <span title={task.paused || undefined} data-testid="task-state">{taskState(task)}</span>
                        {task.paused && !task.closed && (
                            <span data-testid="task-paused-reason">{t("team_task_paused_by").replace("{who}", name(task.paused_by)).replace("{reason}", task.paused)}</span>
                        )}
                        <span className="task_detail__created_at" data-testid="task-created-at" title={task.created_at}>{t("team_task_created_at").replace("{when}", formatWhen(task.created_at, now))}</span>
                        <span>{t("team_task_owner")}: {name(task.owner)}</span>
                        <span>{t("team_task_assignee")}: {name(task.assignee)}</span>
                        <span>{t("team_task_holder")}: {name(task.holder)}</span>
                        {task.parent && <span>{t("team_task_parent")}: #{task.parent}</span>}
                        {task.ref && <span>{t("team_task_ref")}: {task.ref}</span>}
                    </div>
                    <TaskTags edit={edit} />
                </div>
            </div>
            {textsMissing && !textsError && (
                <div className="task_detail__history_loading" data-testid="task-texts-loading">{t("team_task_texts_loading")}</div>
            )}
            {description !== undefined && (description || (task.owner === "user" && !task.closed)) ? (
                <DescriptionBlock task={task} description={description} versionsError={!!textsError} owner={name(task.owner)} edit={edit} name={name} />
            ) : null}
            {textsError && (
                <div className="teams_settings__error" data-testid="task-texts-error">
                    {textsError}{" "}
                    <Clickable onClick={() => taskTextsStore.load(team, task, edit.versionsOpen, true)}>
                        <button className="teams_settings__link">{t("team_task_history_retry")}</button>
                    </Clickable>
                </div>
            )}
            {taskNote && (
                <details className="task_detail__note" data-testid="task-note">
                    <summary>
                        {t("team_task_note")}
                        <span className="task_detail__entry_meta"> · {t("team_task_note_meta").replace("{who}", name(task.note_by)).replace("{when}", new Date(task.note_at).toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }))}</span>
                    </summary>
                    <Markdown className="task_detail__entry_text" text={taskNote} />
                </details>
            )}
            {textsHere && <TaskHistory team={team} task={task} name={name} />}
            {textsHere && historyError && (
                <div className="teams_settings__error" data-testid="task-history-error">
                    {historyError}{" "}
                    <Clickable onClick={() => taskHistoryStore.load(team, task, true)}>
                        <button className="teams_settings__link">{t("team_task_history_retry")}</button>
                    </Clickable>
                </div>
            )}
            {historyHere && !task.closed && (
                <>
                    <div className="task_detail__comment task_detail__comment--editor" data-testid="task-comment">
                        <TaskTextEditor draft={edit.comment} testId="task-comment-editor" actions={
                            <Clickable onClick={() => edit.sendComment()}>
                                <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!edit.canSend} data-testid="task-comment-send">{t("team_task_comment")}</button>
                            </Clickable>
                        } />
                        {edit.error && !edit.editingDescription && <div className="teams_settings__error">{edit.error}</div>}
                    </div>
                    <div className="teams_settings__actions">
                        <SelectInput className="teams_settings__select_input--inline" value="" placeholder={t("team_task_assign_to")}
                                options={team.members.filter(m => m.on).map(m => ({ value: m.member_id, title: m.name }))}
                                onChange={v => { if (v) run(() => team.ui_assign_task(task.id, v)); }} />
                        <Clickable onClick={() => run(() => team.ui_watch_task(task.id, !watching))}>
                            <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{watching ? t("team_task_unwatch") : t("team_task_watch")}</button>
                        </Clickable>
                        <Clickable onClick={() => task.paused ? run(() => team.ui_resume_task(task.id)) : setPausing("")}>
                            <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" data-testid="task-pause-toggle">{task.paused ? t("team_task_resume") : t("team_task_pause")}</button>
                        </Clickable>
                        <span className="teams_settings__spacer" />
                        <Clickable onClick={() => run(() => team.ui_close_task(task.id, ""))}>
                            <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" data-testid="task-close">{t("team_task_close")}</button>
                        </Clickable>
                        <Clickable onClick={() => setConfirmDrop(true)}>
                            <button className="activity_bar__dialog_btn activity_bar__dialog_btn--danger" data-testid="task-drop">{t("team_task_drop")}</button>
                        </Clickable>
                    </div>
                    {task.worktree && (
                        <div className="task_detail__lost" data-testid="task-lost">
                            {lost === null ? (
                                <Clickable onClick={findLost}>
                                    <button className="teams_settings__link" disabled={finding} data-testid="task-find-lost">
                                        {finding ? t("team_task_finding_lost") : t("team_task_find_lost")}
                                    </button>
                                </Clickable>
                            ) : lost.length === 0 ? (
                                <div className="task_detail__lost_empty">{t("team_task_no_lost")}</div>
                            ) : (
                                <>
                                    <div className="activity_bar__settings_section_title">{t("team_task_lost_title")}</div>
                                    {lost.map(x => (
                                        <div key={x.commit_id} className="task_detail__lost_row" data-testid={`lost-${x.commit_id.slice(0, 12)}`}>
                                            <span className="task_detail__lost_title">{x.title || "—"}</span>
                                            <span className="task_detail__lost_meta">
                                                {x.commit_id.slice(0, 12)} · {x.files.length} {t("team_task_files")} · {t("team_task_lost_dropped")}{x.reason ? ` — ${x.reason}` : ""}
                                            </span>
                                            <Clickable onClick={() => restore(x.commit_id)}>
                                                <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" data-testid={`restore-${x.commit_id.slice(0, 12)}`}>{t("team_task_restore")}</button>
                                            </Clickable>
                                        </div>
                                    ))}
                                </>
                            )}
                            {note && <div className="task_detail__lost_empty">{note}</div>}
                        </div>
                    )}
                    {confirmDrop && (
                        <div className="task_detail__confirm" data-testid="task-drop-confirm">
                            <span>{t("team_task_drop_confirm").replace("{id}", task.id)}</span>
                            <div className="teams_settings__actions">
                                <span className="teams_settings__spacer" />
                                <Clickable onClick={() => setConfirmDrop(false)}>
                                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button>
                                </Clickable>
                                <Clickable onClick={() => { setConfirmDrop(false); run(() => team.ui_drop_task(task.id, "")); }}>
                                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--danger" data-testid="task-drop-yes">{t("team_task_drop")}</button>
                                </Clickable>
                            </div>
                        </div>
                    )}
                </>
            )}
            {historyHere && task.closed && (
                // Reopen: the optional reason goes into the task's history with the 'reopened' event.
                <div className="task_detail__comment" data-testid="task-reopen">
                    <TextInput isTextArea rows={2} className="teams_settings__textarea" placeholder={t("team_task_reopen_placeholder")}
                              value={reason} onChange={setReason} testId="task-reopen-reason" />
                    <Clickable onClick={() => run(async () => { await team.ui_reopen_task(task.id, reason.trim()); setReason(""); })}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" data-testid="task-reopen-btn">{t("team_task_reopen")}</button>
                    </Clickable>
                </div>
            )}
            {pausing !== null && (
                <Dialog title={t("team_task_pause_title").replace("{id}", task.id)} onClose={() => setPausing(null)}>
                    <div className="task_detail__pause_hint">{t("team_task_pause_hint")}</div>
                    <TextInput isTextArea rows={3} className="teams_settings__textarea" placeholder={t("team_task_pause_placeholder")}
                              value={pausing} onChange={setPausing} testId="task-pause-reason" />
                    <div className="teams_settings__actions">
                        <span className="teams_settings__spacer" />
                        <Clickable onClick={() => setPausing(null)}>
                            <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button>
                        </Clickable>
                        <Clickable onClick={() => { const r = pausing.trim(); if (r) { setPausing(null); run(() => team.ui_pause_task(task.id, r)); } }}>
                            <button data-dialog-button="main" className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!pausing.trim()} data-testid="task-pause-confirm">{t("team_task_pause")}</button>
                        </Clickable>
                    </div>
                </Dialog>
            )}
            {error && <div className="teams_settings__error">{error}</div>}
        </div>
    );
});
