import { Icon } from "@/components/toolkit/Icon";
import React, { lazy, Suspense } from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import { appStore } from "@/app_store";
import type { TaskTextDraft } from "./task_edit_store";

const MilkdownEditor = lazy(() => import("@/components/toolkit/MilkdownEditor").then(m => ({ default: m.MilkdownEditor })));

// Markdown editor for a task text with an "add image" button; images can also be pasted or dropped.
// `actions` are the buttons next to the image button (Send, Save, Cancel).
export const TaskTextEditor = observer(function TaskTextEditor(props: { draft: TaskTextDraft; actions: React.ReactNode; testId?: string }) {
    const { draft } = props;
    const input = React.useRef<HTMLInputElement>(null);
    return (
        <div className="task_detail__editor" data-testid={props.testId}>
            <Suspense fallback={<div className="task_detail__editor_loading">…</div>}>
                <MilkdownEditor
                    key={draft.editorKey}
                    store={draft.editor}
                    value={draft.text}
                    fontSize={appStore.settings.scaleFont(14)}
                    onChange={(v: string) => draft.setText(v)}
                />
            </Suspense>
            <div className="task_detail__editor_actions">
                <Clickable onClick={() => input.current?.click()}>
                    <button className="attachments__add_btn" title={t("team_task_add_image")} data-testid="task-add-image"><Icon name="image" /></button>
                </Clickable>
                <input ref={input} type="file" accept="image/*" multiple hidden onChange={e => {
                    if (e.target.files) draft.addImages(Array.from(e.target.files));
                    e.target.value = "";  // picking the same file again fires onChange
                }} />
                {draft.uploading && <span className="task_detail__entry_meta">{t("team_task_uploading")}</span>}
                <span className="teams_settings__spacer" />
                {props.actions}
            </div>
            {draft.error && <div className="teams_settings__error">{draft.error}</div>}
        </div>
    );
});
