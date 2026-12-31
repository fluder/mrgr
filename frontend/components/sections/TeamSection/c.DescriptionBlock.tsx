import React from "react";
import { observer } from "mobx-react-lite";
import { Markdown } from "@/components/toolkit/Markdown";
import { Clickable } from "@/components/toolkit/Clickable";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import { t } from "@/i18n";
import { formatWhen, useMinuteClock } from "@/utils/relative_time";
import type { TaskEditStore } from "./task_edit_store";
import { TaskTextEditor } from "./c.TaskTextEditor";
import { EntryFiles, timeOf } from "./c.TaskHistory";
import { Icon } from "@/components/toolkit/Icon";

// The task's description: Markdown with a small edit button at its top right; editing swaps it for the
// editor with Save and Cancel. A closed task is not edited.
export const DescriptionBlock = observer(function DescriptionBlock(props: { task: TeamTaskData; description: string; versionsError: boolean; owner: string; edit: TaskEditStore; name: (party: string) => string }) {
    const { task, description, owner, edit, name } = props;
    const canEdit = !task.closed;
    const { versions, viewed } = edit;
    const now = useMinuteClock();
    const last = edit.lastVersion;
    const count = edit.versionCount;
    const meta = (
        <div className="task_detail__entry_meta">
            {t("team_task_description")} · {t("team_task_description_meta").replace("{who}", owner)}
            {edit.edited && <span className="task_detail__edited" data-testid="task-description-edited"> · {t("team_task_description_edited")}</span>}
            {count > 1 && (
                <>
                    {" · "}
                    <Clickable onClick={() => edit.toggleVersions()}>
                        <button className="task_detail__versions_btn" aria-expanded={edit.versionsOpen} data-testid="task-description-versions-btn">
                            {t("team_task_versions").replace("{n}", String(count))} <Icon name={edit.versionsOpen ? "chevron-up" : "chevron-down"} />
                        </button>
                    </Clickable>
                </>
            )}
            {last && (
                <div className="task_detail__edited_at" data-testid="task-description-edited-at" title={last.at}>
                    {t("team_task_description_edited_at").replace("{when}", formatWhen(last.at, now)).replace("{who}", name(last.who))}
                </div>
            )}
        </div>
    );
    if (edit.editingDescription) {
        return (
            <div className="task_detail__description" data-testid="task-description-edit">
                <TaskTextEditor draft={edit.description} testId="task-description-editor" actions={
                    <>
                        <Clickable onClick={() => edit.cancelEditingDescription()}>
                            <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" disabled={edit.saving} data-testid="task-description-cancel">{t("settings_cancel")}</button>
                        </Clickable>
                        <Clickable onClick={() => edit.saveDescription()}>
                            <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!edit.canSaveDescription} data-testid="task-description-save">{t("team_task_save")}</button>
                        </Clickable>
                    </>
                } />
                {edit.error && <div className="teams_settings__error">{edit.error}</div>}
            </div>
        );
    }
    return (
        <div className="task_detail__description task_detail__description--view" data-testid="task-description">
            {description && meta}
            {canEdit && (
                <Clickable onClick={() => edit.startEditingDescription(description)}>
                    <button className="task_detail__edit_btn" title={t(description ? "team_task_edit_description" : "team_task_add_description")}
                            data-testid="task-description-edit-btn"><Icon name="edit" line /></button>
                </Clickable>
            )}
            {edit.versionsOpen && edit.versionsMissing && !props.versionsError && (
                <div className="task_detail__history_loading" data-testid="task-versions-loading">{t("team_task_versions_loading")}</div>
            )}
            {edit.versionsOpen && !edit.versionsMissing && (
                <ol className="task_detail__versions" data-testid="task-description-versions">
                    {versions.map(v => (
                        <li key={v.n}>
                            <Clickable onClick={() => edit.viewVersion(v.n === versions.length ? null : v.n)}>
                                <button className={"task_detail__version" + ((viewed?.n ?? versions.length) === v.n ? " task_detail__version--active" : "")}
                                        data-testid={`task-description-version-${v.n}`}>
                                    {t("team_task_version").replace("{n}", String(v.n)).replace("{who}", name(v.who)).replace("{when}", timeOf(v.at))}
                                    {v.n === versions.length && " · " + t("team_task_version_current")}
                                </button>
                            </Clickable>
                        </li>
                    ))}
                </ol>
            )}
            {viewed ? (
                <div className="task_detail__old_version" data-testid="task-description-old">
                    <div className="task_detail__entry_meta">
                        {t("team_task_version_old").replace("{n}", String(viewed.n)).replace("{who}", name(viewed.who)).replace("{when}", timeOf(viewed.at))}
                        {" · "}
                        <Clickable onClick={() => edit.viewVersion(null)}>
                            <button className="task_detail__versions_btn" data-testid="task-description-version-back">{t("team_task_version_back")}</button>
                        </Clickable>
                    </div>
                    <Markdown className="task_detail__entry_text" text={viewed.text} />
                    <EntryFiles text={viewed.text} attachments={viewed.attachments} />
                </div>
            ) : (
                <>
                    {description
                        ? <Markdown className="task_detail__entry_text" text={description} />
                        : <div className="task_detail__entry_meta">{t("team_task_description_placeholder")}</div>}
                    <EntryFiles text={description} attachments={task.attachments} />
                </>
            )}
        </div>
    );
});
