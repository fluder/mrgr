import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import type { ProjectTeamStore } from "@/app_store/agent";
import { t } from "@/i18n";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";

// Create a task: optional id, title, optional assignee, optional description (set once, here).
export const NewTask = observer(function NewTask(props: { team: ProjectTeamStore }) {
    const { team } = props;
    const [id, setId] = React.useState("");
    const [title, setTitle] = React.useState("");
    const [assignee, setAssignee] = React.useState("");
    const [description, setDescription] = React.useState("");
    const [error, setError] = React.useState<string | null>(null);
    useUnsavedChanges(!!(id.trim() || title.trim() || description.trim()));
    const create = async () => {
        setError(null);
        try {
            await team.ui_create_task(id.trim(), title.trim(), assignee || null, description.trim());
            setId(""); setTitle(""); setAssignee(""); setDescription("");
        } catch (e: any) { setError(e?.message ?? String(e)); }
    };
    return (
        <>
            <div className="team_section__new">
                <TextInput className="teams_settings__input" placeholder={t("team_task_id_placeholder")} value={id} onChange={setId} testId="new-task-id" />
                <TextInput className="teams_settings__input" placeholder={t("team_task_title_placeholder")} value={title} onChange={setTitle} testId="new-task-title" />
                <SelectInput testId="new-task-assignee" value={assignee} onChange={v => setAssignee(v ?? "")}
                    options={[{ value: "", title: t("team_task_no_assignee") }, ...team.members.filter(m => m.on).map(m => ({ value: m.member_id, title: m.name }))]} />
                <Clickable onClick={create}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!title.trim()} data-testid="new-task-create">{t("team_create_task")}</button>
                </Clickable>
            </div>
            <TextInput isTextArea rows={3} className="teams_settings__textarea" placeholder={t("team_task_description_placeholder")}
                       value={description} onChange={setDescription} testId="new-task-description" />
            {error && <div className="teams_settings__error">{error}</div>}
        </>
    );
});
