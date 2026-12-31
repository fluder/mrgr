import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { t } from "@/i18n";
import type { TaskEditStore } from "./task_edit_store";
import { Icon } from "@/components/toolkit/Icon";

// The task page's tags: remove with ×, add from the existing ones or type a new one.
export const TaskTags = observer(function TaskTags(props: { edit: TaskEditStore }) {
    const { edit } = props;
    return (
        <>
            <div className="task_detail__tags" data-testid="task-tags">
                {edit.tags.map(({ tag, pending }) => (
                    <span key={tag} className={"team_section__tag team_section__tag--muted team_section__tag--label task_detail__tag" + (pending ? " task_detail__tag--pending" : "")}>
                        {tag}
                        <Clickable onClick={() => edit.removeTag(tag)}>
                            <button className="task_detail__tag_remove" disabled={pending} title={t("team_task_remove_tag").replace("{tag}", tag)}
                                    aria-label={t("team_task_remove_tag").replace("{tag}", tag)} data-testid={`task-tag-remove-${tag}`}><Icon name="x" line /></button>
                        </Clickable>
                    </span>
                ))}
                <SelectInput className="task_detail__tag_add" testId="task-tag-add" searchable allowCustom value=""
                             placeholder={t("team_task_add_tag")} searchPlaceholder={t("team_task_tag_search")}
                             emptyText={t("team_task_no_tags")} customTitle={tag => t("team_task_new_tag").replace("{tag}", tag)}
                             options={edit.tagSuggestions.map(tag => ({ value: tag, title: tag }))}
                             onChange={tag => { if (tag) edit.addTag(tag); }} />
            </div>
            {edit.tagError && <div className="teams_settings__error" data-testid="task-tag-error">{edit.tagError}</div>}
        </>
    );
});
