import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Markdown } from "@/components/toolkit/Markdown";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import type { TaskEntryData } from "@/app_store/agent/TaskEntry.generated";
import { t } from "@/i18n";
import { AttachmentList } from "@/components/AgentPane/attachments";
import type { AttachmentData } from "@/components/AgentPane/attachments/api";

const PAGE = 20;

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

// Description block, the comments, then the other events a page at a time (oldest first within a page); opens on the newest page.
export const TaskHistory = observer(function TaskHistory(props: { task: TeamTaskData; name: (party: string) => string }) {
    const { task, name } = props;
    const { description, entries: all } = splitHistory(task);
    // Comments stay visible; only the other events (status changes, transfers, landings...) are collapsed.
    const comments = all.filter(h => h.event === "comment");
    const entries = all.filter(h => h.event !== "comment");
    // Pages back from the newest one, so new entries keep showing while on the newest page.
    const [back, setBack] = React.useState(0);
    React.useEffect(() => setBack(0), [task.id]);
    const pages = Math.max(1, Math.ceil(entries.length / PAGE));
    const page = Math.min(back, pages - 1);
    const end = entries.length - page * PAGE;
    const start = Math.max(0, end - PAGE);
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
                    {comments.map((h, i) => <Entry key={i} entry={h} name={name} />)}
                </section>
            )}
            {entries.length > 0 && <details key={task.id} className="task_detail__history" data-testid="task-history">
                <summary data-testid="task-history-toggle">
                    {t("team_task_history")}
                    <span className="task_detail__entry_meta"> · {entries.length}</span>
                </summary>
                {pages > 1 && (
                    <div className="task_detail__section_title">
                        <span className="task_detail__pager" data-testid="task-history-pager">
                            <Clickable onClick={() => setBack(Math.min(page + 1, pages - 1))}>
                                <button className="task_detail__page_btn" disabled={start === 0}>‹ {t("team_task_older")}</button>
                            </Clickable>
                            <span>{t("team_task_page").replace("{from}", String(start + 1)).replace("{to}", String(end)).replace("{n}", String(entries.length))}</span>
                            <Clickable onClick={() => setBack(Math.max(page - 1, 0))}>
                                <button className="task_detail__page_btn" disabled={page === 0}>{t("team_task_newer")} ›</button>
                            </Clickable>
                        </span>
                    </div>
                )}
                {entries.slice(start, end).map((h, i) => <Entry key={start + i} entry={h} name={name} />)}
            </details>}
        </>
    );
});
