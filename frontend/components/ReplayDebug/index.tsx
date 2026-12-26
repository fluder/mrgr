import React from "react";
import { observer } from "mobx-react-lite";
import { t } from "@/i18n";
import { recorderStore } from "@/recorder/store";
import { replayDebugStore as store, LinkState } from "./store";
import { Dialog } from "@/components/toolkit/Dialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { useAction } from "@/components/toolkit/InputProvider";
import { isTouchDevice } from "@/utils/device";
import "./s.replay_debug.css";

// `rr-block` on the dialogs: the debug tools are not part of the recording.

const LinkRow = observer(function LinkRow(props: { state: LinkState; url: string | null; onRetry: () => void }) {
    if (props.state === "loading") return <div className="replay_debug__hint">{t("replay_debug_link_loading")}</div>;
    if (props.state === "failed") {
        return (
            <div className="replay_debug__row">
                <span className="replay_debug__error">{t("replay_debug_link_failed")}</span>
                <button className="replay_debug__btn" onClick={props.onRetry}>{t("replay_debug_retry")}</button>
            </div>
        );
    }
    if (props.state === "ready" && props.url) {
        return (
            <div className="replay_debug__row">
                <span className="replay_debug__link">{props.url}</span>
                <CopyButton text={props.url} />
            </div>
        );
    }
    return null;
});

// Registered only while the account is recorded: otherwise the key stays with the page (the code editor's indent).
function MarkHotkey() {
    useAction("replay-debug", "add-mark", () => store.openMarkDialog(), []);
    return null;
}

export const ReplayDebug = observer(function ReplayDebug() {
    if (!recorderStore.recording) return null;
    return (
        <>
            {!isTouchDevice() && <MarkHotkey />}
            {store.debugOpen && (
                <div className="rr-block">
                    <Dialog title={t("replay_debug_title")} onClose={() => store.closeDebug()}>
                        <div className="replay_debug">
                            <div className="replay_debug__label">{t("replay_debug_link")}</div>
                            <LinkRow state={store.linkState} url={store.link} onRetry={() => store.loadLink()} />
                            <div className="replay_debug__label">{t("replay_debug_mark")}</div>
                            <div className="replay_debug__row">
                                <TextInput
                                    className="replay_debug__input"
                                    value={store.markName}
                                    placeholder={t("replay_debug_mark_placeholder")}
                                    onChange={v => store.setMarkName(v)}
                                    submitOnEnter
                                    onEnter={() => store.addMarkWithCut()}
                                />
                                <button data-dialog-button="main"
                                    className="replay_debug__btn"
                                    disabled={store.markName.trim() === "" || store.cutState === "loading"}
                                    onClick={() => store.addMarkWithCut()}
                                >
                                    {t("replay_debug_add_mark")}
                                </button>
                            </div>
                            {store.cutState !== "idle" && (
                                <>
                                    <div className="replay_debug__label">{t("replay_debug_cut_link")}: {store.cutName}</div>
                                    <LinkRow state={store.cutState} url={store.cutLink} onRetry={() => store.retryCut()} />
                                </>
                            )}
                        </div>
                    </Dialog>
                </div>
            )}
            {store.markDialogOpen && (
                <div className="rr-block">
                    <Dialog title={t("replay_debug_mark")} onClose={() => store.closeMarkDialog()}>
                        <div className="replay_debug">
                            <TextInput
                                className="replay_debug__input"
                                autoFocus
                                value={store.markName}
                                placeholder={t("replay_debug_mark_placeholder")}
                                onChange={v => store.setMarkName(v)}
                                submitOnEnter
                                onEnter={() => store.saveMarkFromDialog()}
                            />
                        </div>
                    </Dialog>
                </div>
            )}
        </>
    );
});
