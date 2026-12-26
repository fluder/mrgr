import React from "react";
import { observer } from "mobx-react-lite";
import { Markdown } from "@/components/toolkit/Markdown";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import type { TaskEntryData } from "@/app_store/agent/TaskEntry.generated";
import { t } from "@/i18n";
import { AttachmentList } from "@/components/AgentPane/attachments";
import type { AttachmentData } from "@/components/AgentPane/attachments/api";
import { Pager, usePages } from "./c.Pager";

const EVENTS_PAGE = 20;
const COMMENTS_PAGE = 5;

export const timeOf = (iso: string) => {
    const d = new Date(iso);
    return isNaN(d.getTime()) ? iso : d.toLocaleString([], { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
};

// A task without a description field uses its first comment as the description (by convention: what the user
// asked); the rest is its history.
export function splitHistory(task: TeamTaskData): { description: TaskEntryData | null; entries: TaskEntryData[] } {
    if (task.description) return { description: null, entries: task.history };
    const i = task.history.findIndex(h => h.event === "comment");
    if (i < 0) return { description: null, entries: task.history };
    return { description: task.history[i], entries: task.history.filter((_, j) => j !== i) };
}

// Files of an entry that its text does not show itself (everything but the images the text refers to).
// 
export function EntryFiles(props: { text: string; attachments?: AttachmentData[] }) {
    const rest = (props.attachments ?? []).filter(a => !props.text.includes("attachment:" + a.id));
    return rest.length ? <AttachmentList items={rest} /> : null;
}

function Entry(props: { entry: TaskEntryData; name: (party: string) => string }) {
    const { entry, name } = props;
    return (
        <div className={`task_detail__entry task_detail__entry--${entry.event}`}>
            <span className="task_detail__entry_meta">{timeOf(entry.at)} · {name(entry.actor)} · {entry.event}
                {entry.edited_at && <> · {t("team_task_comment_edited").replace("{when}", timeOf(entry.edited_at))}</>}</span>
            {entry.text && <Markdown className="task_detail__entry_text" text={entry.text} />}
            <EntryFiles text={entry.text} attachments={entry.attachments} />
        </div>
    );
}

// Description block, the comments, then the other events, both a page at a time (oldest first within a page); open on the newest page.
export const TaskHistory = observer(function TaskHistory(props: { task: TeamTaskData; name: (party: string) => string }) {
    const { task, name } = props;
    const { description, entries: all } = splitHistory(task);
    // Comments stay visible; only the other events (status changes, transfers, landings...) are collapsed.
    const comments = all.filter(h => h.event === "comment");
    const entries = all.filter(h => h.event !== "comment");
    const commentPages = usePages(comments, COMMENTS_PAGE, task.id);
    const eventPages = usePages(entries, EVENTS_PAGE, task.id);
    return (
        <>
            {description && (
                <section className="task_detail__description" data-testid="task-description">
                    <div className="task_detail__section_title">{t("team_task_description_title")}</div>
                    <Entry entry={description} name={name} />
                </section>
            )}
            {comments.length > 0 && (
                <section className="task_detail__comments" data-testid="task-comments">
                    {commentPages.paged && <Pager pages={commentPages} testId="task-comments-pager" />}
                    {commentPages.shown.map((h, i) => <Entry key={commentPages.start + i} entry={h} name={name} />)}
                </section>
            )}
            {entries.length > 0 && <details key={task.id} className="task_detail__history" data-testid="task-history">
                <summary data-testid="task-history-toggle">
                    {t("team_task_history")}
                    <span className="task_detail__entry_meta"> · {entries.length}</span>
                </summary>
                {eventPages.paged && <Pager pages={eventPages} testId="task-history-pager" />}
                {eventPages.shown.map((h, i) => <Entry key={eventPages.start + i} entry={h} name={name} />)}
            </details>}
        </>
    );
});
