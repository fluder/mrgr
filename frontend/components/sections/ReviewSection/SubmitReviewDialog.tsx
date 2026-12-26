import React from "react";
import { observer } from "mobx-react-lite";
import { Dialog } from "@/components/toolkit/Dialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { t } from "@/i18n";
import type { ReviewSectionStore, SubmitOption } from "./store";

const OPTIONS: { id: SubmitOption; label: "review_submit_opt_land" | "review_agent_request_changes" | "review_agent_reject_all" | "review_agent_drop_all" }[] = [
    { id: "land", label: "review_submit_opt_land" },
    { id: "request", label: "review_agent_request_changes" },
    { id: "reject", label: "review_agent_reject_all" },
    { id: "drop", label: "review_agent_drop_all" },
];

let dialogSeq = 0; // radio names must differ per mounted dialog (Review and embedded Team changes each mount one)

// The Submit review modal: what to do with a delivery (land / send back / reject / drop), with a message.
export const SubmitReviewDialog = observer((props: { store: ReviewSectionStore }) => {
    const uid = React.useRef(++dialogSeq).current;
    const store = props.store;
    const m = store.submitModal;
    if (!m) return null;
    const reason = store.submitDisabledReason();
    const busy = store.submittingSession === m.sessionId || store.isPendingSession(m.sessionId);
    // A missing message is plain from the empty field: a quiet hint, not a warning.
    const blocked = !!reason && !busy && reason.key !== "review_submit_hint_message";
    const messageHint = m.option === "land" ? "review_submit_message_land" : m.option === "request" ? "review_agent_comment_placeholder" : "review_agent_reason_placeholder";

    const onKeyDown = (e: React.KeyboardEvent) => {
        if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
        const tag = (e.target as HTMLElement).tagName;
        if (tag === "BUTTON") return;
        if (tag === "TEXTAREA" && !(e.ctrlKey || e.metaKey)) return;
        e.preventDefault();
        store.confirmSubmitModal();
    };

    return (
        <Dialog title={t("review_agent_submit")} onClose={() => store.closeSubmitModal()}>
            <div className="review_section__submit_dialog" data-testid="review-submit-dialog" onKeyDown={onKeyDown}>
                <TextInput
                    isTextArea
                    autoFocus
                    rows={4}
                    className="review_section__commit_input"
                    placeholder={t(messageHint)}
                    value={m.message}
                    onChange={v => store.setSubmitMessage(v)}
                    testId="review-submit-message"
                />
                <div className="review_section__submit_options" role="radiogroup">
                    {OPTIONS.map(o => (
                        <React.Fragment key={o.id}>
                            <label className="review_section__submit_opt">
                                <input type="radio" name={`review-submit-option-${uid}`} data-testid={`review-submit-option-${o.id}`}
                                    checked={m.option === o.id} disabled={busy} onChange={() => store.setSubmitOption(o.id)} />
                                <span>{t(o.label)}</span>
                            </label>
                            {o.id === "land" && m.option === "land" && (
                                <div className="review_section__submit_sub">
                                    {(["commits", "uncommitted"] as const).map(mode => (
                                        <label key={mode} className="review_section__submit_opt">
                                            <input type="radio" name={`review-submit-mode-${uid}`} data-testid={`review-submit-mode-${mode}`}
                                                checked={store.submitMode === mode} disabled={busy} onChange={() => store.setSubmitMode(mode)} />
                                            <span>{t(mode === "commits" ? "review_agent_mode_commits" : "review_agent_mode_uncommitted")}</span>
                                        </label>
                                    ))}
                                    {store.submitMode === "commits" && (
                                        <div className="review_section__submit_sub">
                                            <label className="review_section__submit_opt">
                                                <input type="checkbox" data-testid="review-submit-squash"
                                                    checked={m.squash} disabled={busy} onChange={e => store.setSubmitSquash(e.target.checked)} />
                                                <span>{t("review_submit_squash")}</span>
                                            </label>
                                            {m.squash && (
                                                <TextInput
                                                    className="review_section__commit_input"
                                                    placeholder={t("review_submit_squash_placeholder")}
                                                    value={store.submitSquashDescription}
                                                    onChange={v => store.setSubmitSquashDescription(v)}
                                                    testId="review-submit-squash-description"
                                                />
                                            )}
                                        </div>
                                    )}
                                </div>
                            )}
                        </React.Fragment>
                    ))}
                </div>
                <div className={"review_section__submit_hint" + (blocked ? " review_section__submit_hint--blocked" : "")} role="status" data-testid="review-submit-hint">
                    {blocked && <Icon name="warning" className="review_section__submit_hint_icon" />}
                    {reason && !busy && (
                        <div className="review_section__submit_hint_text">
                            {t(reason.key)}
                            {reason.conflicts && (
                                <ul className="review_section__submit_conflicts">
                                    {reason.conflicts.map(c => <li key={c.id}>{c.title}: {c.files}</li>)}
                                </ul>
                            )}
                        </div>
                    )}
                </div>
                <div className="confirm_dialog__actions">
                    <Clickable onClick={() => store.closeSubmitModal()}>
                        <button className="confirm_dialog__btn confirm_dialog__btn--cancel" data-testid="review-submit-cancel" disabled={busy}>{t("settings_cancel")}</button>
                    </Clickable>
                    <Clickable onClick={() => store.confirmSubmitModal()}>
                        <button data-dialog-button="main" className={`confirm_dialog__btn review_section__submit_do review_section__submit_do--${store.submitTone}`} data-testid="review-submit-confirm" disabled={reason !== null}>
                            {busy ? <span className="review_section__file_action_spinner" aria-hidden /> : null}
                            {busy ? t("review_agent_submitting") : t(store.submitActionKey)}
                        </button>
                    </Clickable>
                </div>
            </div>
        </Dialog>
    );
});
