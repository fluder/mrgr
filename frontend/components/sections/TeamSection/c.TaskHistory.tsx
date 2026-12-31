import React from "react";
import { observer } from "mobx-react-lite";
import { Markdown } from "@/components/toolkit/Markdown";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import type { TaskEntryData } from "@/app_store/agent/TaskEntry.generated";
import { t } from "@/i18n";
import { AttachmentList } from "@/components/AgentPane/attachments";
import type { AttachmentData } from "@/components/AgentPane/attachments/api";
import { Pager, usePages } from "./c.Pager";
import { isTaskStub, taskHistoryStore } from "./task_history_store";
import { taskTextsStore } from "./task_texts_store";
import { OlderHistory } from "./c.OlderHistory";
import type { ProjectTeamStore } from "@/app_store/agent";

const EVENTS_PAGE = 20;
const COMMENTS_PAGE = 5;

export const timeOf = (iso: string) => {
    const d = new Date(iso);
    return isNaN(d.getTime()) ? iso : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

// A task without a description field uses its first comment as the description (by convention: what the user
// asked); the rest is its history.
// A stub has that comment apart (and may have its texts apart too), and its loaded history comes without it.
export function splitHistory(task: TeamTaskData, history: TaskEntryData[]): { description: TaskEntryData | null; entries: TaskEntryData[] } {
    if (isTaskStub(task)) {
        const texts = taskTextsStore.get(task);
        return { description: texts.description ? null : texts.description_comment ?? null, entries: history };
    }
    if (task.description) return { description: null, entries: history };
    const i = history.findIndex(h => h.event === "comment");
    if (i < 0) return { description: null, entries: history };
    return { description: history[i], entries: history.filter((_, j) => j !== i) };
}

// Files of an entry that its text does not show itself (everything but the images the text refers to).
// 
export function EntryFiles(props: { text: string; attachments?: AttachmentData[] }) {
    const rest = (props.attachments ?? []).filter(a => !props.text.includes("attachment:" + a.id));
    return rest.length ? <AttachmentList items={rest} /> : null;
}

// Texts written by the agent itself on a close: not a reason somebody typed.
const AUTO_CLOSE = /^(closed by user$|merged into |dropped with all its work)/;

// What stands in the comments: the comments, and what was typed when reopening or closing the task.
function isComment(h: TaskEntryData): boolean {
    if (h.event === "comment") return true;
    if (!h.text.trim()) return false;
    return h.event === "reopened" || (h.event === "closed" && h.actor !== "mrgr" && !AUTO_CLOSE.test(h.text));
}

// The small word of a reopen or close among the comments.
const commentLabel = (h: TaskEntryData) =>
    h.event === "reopened" ? t("team_task_event_reopened") : h.event === "closed" ? t("team_task_event_closed") : h.event;

function Entry(props: { entry: TaskEntryData; name: (party: string) => string; comment?: boolean }) {
    const { entry, name, comment } = props;
    return (
        <div className={`task_detail__entry task_detail__entry--${comment ? "comment" : entry.event}`}>
            <span className="task_detail__entry_meta">{timeOf(entry.at)} · {name(entry.actor)} · {comment ? commentLabel(entry) : entry.event}
                {entry.edited_at && <> · {t("team_task_comment_edited").replace("{when}", timeOf(entry.edited_at))}</>}</span>
            {entry.text && <Markdown className="task_detail__entry_text" text={entry.text} />}
            <EntryFiles text={entry.text} attachments={entry.attachments} />
        </div>
    );
}

// Description block, the comments, then the other events, oldest first. A stub shows what is loaded and reads
// older entries on scrolling up; a history that came with the task is shown a page at a time, newest first.
export const TaskHistory = observer(function TaskHistory(props: { team: ProjectTeamStore; task: TeamTaskData; name: (party: string) => string }) {
    const { team, task, name } = props;
    const stub = isTaskStub(task);
    const start = taskHistoryStore.start(task);
    const loaded = taskHistoryStore.entries(task);
    const { description, entries: all } = splitHistory(task, loaded ?? []);
    // Comments stay visible; only the other events (status changes, transfers, landings...) are collapsed.
    const comments = all.filter(isComment);
    const entries = all.filter(h => !isComment(h));
    // Of a stub only the newest entries are loaded, the count is of all of them: it has every event but 'comment',
    // so the loaded ones that stand in the comments are taken off.
    const eventCount = stub ? task.history_event_count - comments.filter(h => h.event !== "comment").length : entries.length;
    const commentPages = usePages(comments, COMMENTS_PAGE, task.id);
    const eventPages = usePages(entries, EVENTS_PAGE, task.id);
    // Keys count in the whole history, so older entries coming in leave the shown ones in place.
    const keyOf = (h: TaskEntryData) => start + all.indexOf(h);
    return (
        <>
            {description && (
                <section className="task_detail__description" data-testid="task-description">
                    <div className="task_detail__section_title">{t("team_task_description_title")}</div>
                    <Entry entry={description} name={name} />
                </section>
            )}
            {loaded === null && !taskHistoryStore.error(task) && (
                <div className="task_detail__history_loading" data-testid="task-history-loading">{t("team_task_history_loading")}</div>
            )}
            {stub && <OlderHistory key={`older-${task.id}`} team={team} task={task} />}
            {comments.length > 0 && (
                <section className="task_detail__comments" data-testid="task-comments">
                    {!stub && commentPages.paged && <Pager pages={commentPages} testId="task-comments-pager" />}
                    {(stub ? comments : commentPages.shown).map(h => <Entry key={keyOf(h)} entry={h} name={name} comment />)}
                </section>
            )}
            {eventCount > 0 && <details key={task.id} className="task_detail__history" data-testid="task-history">
                <summary data-testid="task-history-toggle">
                    {t("team_task_history")}
                    <span className="task_detail__entry_meta"> · {eventCount}</span>
                </summary>
                {!stub && eventPages.paged && <Pager pages={eventPages} testId="task-history-pager" />}
                {(stub ? entries : eventPages.shown).map(h => <Entry key={keyOf(h)} entry={h} name={name} />)}
            </details>}
        </>
    );
});
