import React from "react";
import { observer } from "mobx-react-lite";
import { t } from "@/i18n";
import { recorderStore } from "@/recorder/store";
import { addMark } from "@/recorder/recorder";
import "./s.recorder_mark.css";
import { Icon } from "@/components/toolkit/Icon";

// Small corner button that adds a titled mark (optionally tied to a task) to the recording.
// `rr-block`: the control itself is not part of the recording.
export const RecorderMark = observer(function RecorderMark() {
    if (!recorderStore.recording) return null;
    const store = recorderStore;
    const canSave = store.markTitle.trim() !== "";
    return (
        <div className="recorder_mark rr-block">
            {store.markFormOpen && (
                <form
                    className="recorder_mark__form"
                    onSubmit={e => { e.preventDefault(); if (canSave) addMark(store.markTitle.trim(), store.markTaskId.trim()); }}
                >
                    <input
                        className="recorder_mark__input"
                        autoFocus
                        value={store.markTitle}
                        placeholder={t("recorder_mark_title_placeholder")}
                        onChange={e => store.setMarkTitle(e.target.value)}
                    />
                    <input
                        className="recorder_mark__input"
                        value={store.markTaskId}
                        placeholder={t("recorder_mark_task_placeholder")}
                        onChange={e => store.setMarkTaskId(e.target.value)}
                    />
                    <div className="recorder_mark__actions">
                        <button type="button" className="recorder_mark__btn" onClick={() => store.closeMarkForm()}>{t("recorder_mark_cancel")}</button>
                        <button type="submit" className="recorder_mark__btn recorder_mark__btn--primary" disabled={!canSave}>{t("recorder_mark_save")}</button>
                    </div>
                </form>
            )}
            <button
                className={"recorder_mark__toggle" + (store.sendFailed ? " recorder_mark__toggle--failed" : "")}
                title={store.sendFailed ? t("recorder_send_failed") : t("recorder_mark_button")}
                onClick={() => store.markFormOpen ? store.closeMarkForm() : store.openMarkForm()}
            >
                <Icon name="record" line />
            </button>
        </div>
    );
});
