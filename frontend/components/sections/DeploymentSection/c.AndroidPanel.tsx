import React from "react";
import { observer } from "mobx-react-lite";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { Icon } from "@/components/toolkit/Icon";
import { StreamViewer } from "@/components/toolkit/StreamViewer";
import { ProgressBar } from "@/components/toolkit/ProgressBar";
import { t } from "@/i18n";
import { SWIPE_GUARD_CLASS } from "@/utils/swipe";
import type { DeploymentSectionStore } from "./store";
import { TabList, TAB_ACTIVE_ATTR, TAB_STICKY_END_ATTR } from "@/components/toolkit/Tabs/c.TabList";
import { androidTabLabel, AndroidSession } from "./android";
import { androidProgress } from "./android_progress";
import "./s.android_view.css";

// Deploy > Android: one tab per emulator of the project (the user's and agents'), like Browser.
export const AndroidPanel = observer(function AndroidPanel(props: { store: DeploymentSectionStore }) {
    const { store } = props;
    const tabs = store.allAndroidTabs;
    const activeId = store.activeAndroidTab;
    const confirmSession = store.androidSessions.find(s => s.id === store.confirmStopAndroidId) ?? null;
    return (
        <div className="deploy_section__browser_panel" data-testid="android-panel">
            <TabList className={`deploy_section__browser_tabs_bar ${SWIPE_GUARD_CLASS}`} activeKey={activeId} fades>
                {tabs.map(tab => (
                    <div
                        key={tab.id}
                        className={"deploy_section__browser_tab" + (tab.id === activeId ? " active" : "")}
                        {...{ [TAB_ACTIVE_ATTR]: tab.id === activeId ? "" : undefined }}
                        onClick={() => store.setActiveAndroidTab(tab.id)}
                        data-testid="android-tab"
                    >
                        <span className="deploy_section__browser_tab_label">{androidTabLabel(tab.session)}</span>
                        <span
                            className="deploy_section__browser_tab_close"
                            title="Stop emulator"
                            onClick={e => { e.stopPropagation(); store.requestStopAndroid(tab.id); }}
                        ><Icon name="x" line /></span>
                    </div>
                ))}
                <button
                    className="deploy_section__browser_new_tab_btn"
                    {...{ [TAB_STICKY_END_ATTR]: "" }}
                    onClick={() => void store.startAndroidSession()}
                    title="Start emulator"
                    data-testid="android-start"
                >+</button>
            </TabList>
            <div className="deploy_section__browser_content">
                {tabs.length === 0 ? (
                    <div className="deploy_section__browser_empty">
                        <button className="deploy_section__deploy_btn" onClick={() => void store.startAndroidSession()}>Start emulator</button>
                    </div>
                ) : (
                    tabs.map(tab => <AndroidView key={tab.id} active={tab.id === activeId} session={tab.session} />)
                )}
            </div>
            {confirmSession && (
                <ConfirmDialog focusStart="main"
                    title="Stop emulator?"
                    message={`${androidTabLabel(confirmSession)} belongs to an agent session; it loses its emulator.`}
                    confirmLabel="Stop"
                    danger
                    onConfirm={() => void store.stopAndroidSession(confirmSession.id)}
                    onCancel={() => store.cancelStopAndroid()}
                />
            )}
        </div>
    );
});

const STATE_LABEL: Record<string, string> = {
    starting: "Starting…",
    booting: "Booting…",
    ready: "Ready",
    stopped: "Stopped",
    failed: "Failed",
};

// One emulator: Android buttons + its live screen once booted (spinner and progress until then).
const AndroidView = observer(function AndroidView(props: { active: boolean; session: AndroidSession | null }) {
    const { active, session } = props;
    const state = session?.state ?? "starting";
    const ready = !!session && state === "ready";
    const press = (action: (s: AndroidSession) => Promise<unknown>) => () => { if (session) void action(session); };
    return (
        <div className={"android_view" + (active ? " android_view--active" : "")} data-testid="android-view">
            <div className="android_view__toolbar">
                <button className="android_view__btn" title="Back" disabled={!ready} onClick={press(s => s.back())}><Icon name="back" line /></button>
                <button className="android_view__btn" title="Home" disabled={!ready} onClick={press(s => s.home())}><Icon name="home" line /></button>
                <button className="android_view__btn" title="Recents" disabled={!ready} onClick={press(s => s.recents())}><Icon name="recents" line /></button>
                <button className="android_view__btn" title="Rotate" disabled={!ready} onClick={press(s => s.rotate())}><Icon name="refresh" line /></button>
                <span className="android_view__label">{androidTabLabel(session)}</span>
                <span className={`android_view__state android_view__state--${state}`} data-testid="android-state">{STATE_LABEL[state] ?? state}</span>
            </div>
            {ready ? (
                <StreamViewer
                    active={active}
                    streamKey={session!.id}
                    whepUrl={session!.whep_url}
                    session={session}
                    viewMode="mobile"
                />
            ) : (
                <AndroidStatus session={session} state={state} />
            )}
        </div>
    );
});

// Start/failed screen: current action, download bar with size, real error text on failure.
const AndroidStatus = observer(function AndroidStatus(props: { session: AndroidSession | null; state: string }) {
    const { session, state } = props;
    const p = androidProgress(session);
    const message = session?.status_message || STATE_LABEL[state];
    if (state === "failed" || state === "stopped") {
        const where = state === "failed" && p.stepText ? t("android_failed_at").replace("{step}", p.stepText.trim()) : null;
        return (
            <div className="android_view__status android_view__status--column">
                {where && <span className="android_view__error_title">{where}</span>}
                <span className="android_view__error">{message}</span>
            </div>
        );
    }
    return (
        <div className="android_view__status android_view__status--column">
            <div className="android_view__step">
                <span className="android_view__spinner" />
                <span data-testid="android-step">{(p.stepText ?? message).trim()}</span>
            </div>
            {p.downloading && (
                <div className="android_view__download">
                    <ProgressBar fraction={p.fraction} />
                    {p.sizeText && <span className="android_view__download_size" data-testid="android-download-size">{p.sizeText}</span>}
                </div>
            )}
        </div>
    );
});
