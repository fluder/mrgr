import React from "react";
import { container } from "@/utils/mobx";
import { Clickable } from "@/components/toolkit/Clickable";
import { ActivityBarStore } from "./store";
import { SSHKeysSettings } from "./SSHKeysSettings";
import { AgentsSettings } from "./AgentsSettings";
import { LanguageServersSettings } from "./LanguageServersSettings";
import { JailSettings } from "./JailSettings";
import { ThemesSettings } from "./ThemesSettings";
import { TeamsSettings } from "./TeamsSettings";
import { NotificationsSettings } from "./NotificationsSettings";
import { t } from "@/i18n";
import { UI_SCALE_MIN, UI_SCALE_MAX, UI_SCALE_STEP, UI_SCALE_DEFAULT } from "@/app_store/settings";
import { useAction } from "@/components/toolkit/InputProvider";
import { TextInput } from "@/components/toolkit/TextInput";
import { DialogBox } from "@/components/toolkit/Dialog/c.DialogBox";

// Number field on the shared TextInput. The text being typed lives in a view-local draft, so
// partial input like "0." survives; a complete number is committed at once (the settings store
// clamps it to its range) and the draft is dropped on blur, showing the stored value again.
// Text that is not a number is never committed, so blur brings the previous value back.
const DECIMAL_RE = /^-?\d+(\.\d+)?$/;
const INTEGER_RE = /^-?\d+$/;
function DecimalInput(props: { value: number; onCommit: (value: number) => void; integer?: boolean }) {
    const re = props.integer ? INTEGER_RE : DECIMAL_RE;
    const [draft, setDraft] = React.useState<string | null>(null);
    return (
        <TextInput
            className="activity_bar__settings_number_input"
            value={draft ?? String(props.value)}
            onChange={v => {
                setDraft(v);
                if (re.test(v)) props.onCommit(parseFloat(v));
            }}
            onBlur={() => setDraft(null)}
        />
    );
}

function ScaleSlider(props: { value: number; onChange: (value: number) => void }) {
    return (
        <div className="activity_bar__settings_slider">
            <input
                type="range"
                min={UI_SCALE_MIN}
                max={UI_SCALE_MAX}
                step={UI_SCALE_STEP}
                value={props.value}
                onChange={e => props.onChange(parseInt(e.target.value, 10))}
            />
            <span className="activity_bar__settings_slider_value">{props.value}%</span>
            <Clickable onClick={() => props.onChange(UI_SCALE_DEFAULT)}>
                <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_ui_scale_reset")}</button>
            </Clickable>
        </div>
    );
}

export const SettingsModal = container((props: { store: ActivityBarStore }) => {
    const store = props.store;

    useAction('settings-modal', 'close', () => store.cancelSettings());

    if (!store.isSettingsModalOpen) return null;

    return (
        <div
            className="activity_bar__dialog_overlay"
            data-input-component="settings-modal"
            data-input-focus="move"
            onMouseDown={() => store.cancelSettings()}
        >
            <DialogBox
                className="activity_bar__dialog activity_bar__settings_modal"
                onMouseDown={e => e.stopPropagation()}
            >
                <div className="activity_bar__dialog_title">{t("settings_title")}</div>
                <div className="activity_bar__settings_layout">
                <div className="activity_bar__settings_tabs">
                    {([
                        { id: "appearance", label: t("settings_tab_appearance") },
                        { id: "tabs",       label: t("settings_tab_tabs") },
                        { id: "ssh-keys",   label: t("settings_tab_ssh_keys") },
                        { id: "agents",     label: t("settings_tab_agents") },
                        { id: "language-servers", label: t("settings_tab_language_servers") },
                        { id: "sandbox",    label: t("settings_tab_sandbox") },
                        { id: "notifications", label: t("settings_tab_notifications") },
                        { id: "teams",      label: t("settings_tab_teams") },
                    ] as const).map(({ id, label }) => (
                        <Clickable key={id} onClick={() => store.setSettingsTab(id)}>
                            <button className={"activity_bar__settings_tab" + (store.settingsTab === id ? " active" : "")}>
                                {label}
                            </button>
                        </Clickable>
                    ))}
                </div>
                <div className={"activity_bar__dialog_body activity_bar__settings_content" + ((store.settingsTab === "agents" || store.settingsTab === "language-servers" || store.settingsTab === "sandbox" || store.settingsTab === "teams") ? " activity_bar__settings_content--wide" : "")}>
                {store.settingsTab === "appearance" && <>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_theme")}</div>
                    <ThemesSettings store={store} />
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_ui_scale_desktop")}</div>
                    <ScaleSlider value={store.currentUiScaleDesktop} onChange={v => store.previewUiScaleDesktop(v)} />
                    <div className="activity_bar__settings_section_title">{t("settings_ui_scale_mobile")}</div>
                    <ScaleSlider value={store.currentUiScaleMobile} onChange={v => store.previewUiScaleMobile(v)} />
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_language")}</div>
                    <div className="activity_bar__language_list">
                        {store.languages.map(lang => (
                            <Clickable key={lang.id} onClick={() => store.previewLanguage(lang.id)}>
                                <button className={"activity_bar__language_item" + (store.currentLanguage === lang.id ? " active" : "")}>
                                    <span className="activity_bar__language_name">{lang.nativeName}</span>
                                    <span className="activity_bar__language_subname">{lang.name}</span>
                                    {store.currentLanguage === lang.id && (
                                        <span className="activity_bar__theme_check">✓</span>
                                    )}
                                </button>
                            </Clickable>
                        ))}
                    </div>
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_editor_guides")}</div>
                    <div className="activity_bar__language_list">
                        {[true, false].map(on => (
                            <Clickable key={String(on)} onClick={() => store.previewEditorHideGuidesAtHighSpeed(on)}>
                                <button className={"activity_bar__language_item" + (store.currentEditorHideGuidesAtHighSpeed === on ? " active" : "")}>
                                    <span className="activity_bar__language_name">{t(on ? "settings_editor_guides_hide_fast" : "settings_editor_guides_always")}</span>
                                    {store.currentEditorHideGuidesAtHighSpeed === on && (
                                        <span className="activity_bar__theme_check">✓</span>
                                    )}
                                </button>
                            </Clickable>
                        ))}
                    </div>
                    {store.currentEditorHideGuidesAtHighSpeed && (
                        <label className="activity_bar__settings_checkbox">
                            <span>{t("settings_editor_guides_speed")}</span>
                            <DecimalInput
                                value={store.currentEditorGuidesHideSpeed}
                                onCommit={v => store.previewEditorGuidesHideSpeed(v)}
                            />
                        </label>
                    )}
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_editor_sticky_scroll")}</div>
                    <div className="activity_bar__language_list">
                        {[true, false].map(on => (
                            <Clickable key={String(on)} onClick={() => store.previewEditorStickyScroll(on)}>
                                <button className={"activity_bar__language_item" + (store.currentEditorStickyScroll === on ? " active" : "")}>
                                    <span className="activity_bar__language_name">{t(on ? "settings_editor_sticky_scroll_on" : "settings_editor_sticky_scroll_off")}</span>
                                    {store.currentEditorStickyScroll === on && (
                                        <span className="activity_bar__theme_check">✓</span>
                                    )}
                                </button>
                            </Clickable>
                        ))}
                    </div>
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_inertia")}</div>
                    {([
                        ["settings_inertia_friction", "touch_inertia_friction", "friction", 0.001],
                        ["settings_inertia_stop_speed", "touch_inertia_stop_speed", "stopSpeed", 0.1],
                        ["settings_inertia_window", "touch_inertia_window_ms", "windowMs", 10],
                    ] as const).map(([label, field, key]) => (
                        <label key={field} className="activity_bar__settings_checkbox">
                            <span>{t(label)}</span>
                            <DecimalInput
                                value={store.currentTouchInertia[key]}
                                onCommit={v => store.previewTouchInertia({ [field]: v })}
                            />
                        </label>
                    ))}
                    <Clickable onClick={() => store.resetTouchInertia()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_inertia_reset")}</button>
                    </Clickable>
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_axis_lock")}</div>
                    {([
                        ["settings_axis_lock_px", "touch_axis_lock_px", "lockPx"],
                        ["settings_axis_lock_ratio", "touch_axis_lock_ratio", "ratio"],
                        ["settings_axis_escape_px", "touch_axis_escape_px", "escapePx"],
                    ] as const).map(([label, field, key]) => (
                        <label key={field} className="activity_bar__settings_checkbox">
                            <span>{t(label)}</span>
                            <DecimalInput
                                value={store.currentTouchAxisLock[key]}
                                onCommit={v => store.previewTouchAxisLock({ [field]: v })}
                            />
                        </label>
                    ))}
                    <Clickable onClick={() => store.resetTouchAxisLock()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_axis_lock_reset")}</button>
                    </Clickable>
                </div>
                </>}
                {store.settingsTab === "tabs" && <>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_max_open_tabs_desktop")}</div>
                    <DecimalInput
                        integer
                        value={store.currentMaxOpenTabsDesktop}
                        onCommit={v => store.previewMaxOpenTabsDesktop(v)}
                    />
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_max_open_tabs_mobile")}</div>
                    <DecimalInput
                        integer
                        value={store.currentMaxOpenTabsMobile}
                        onCommit={v => store.previewMaxOpenTabsMobile(v)}
                    />
                </div>
                <div className="activity_bar__settings_section">
                    <div className="activity_bar__settings_section_title">{t("settings_mobile_layout")}</div>
                    <label className="activity_bar__settings_checkbox">
                        <input
                            type="checkbox"
                            checked={store.currentAccordionCollapsedBottom}
                            onChange={e => store.previewAccordionCollapsedBottom(e.target.checked)}
                        />
                        <span>{t("settings_accordion_collapsed_bottom")}</span>
                    </label>
                </div>
                </>}
                {store.settingsTab === "ssh-keys" && <SSHKeysSettings />}
                {store.settingsTab === "agents" && <AgentsSettings />}
                {store.settingsTab === "language-servers" && <LanguageServersSettings />}
                {store.settingsTab === "sandbox" && <JailSettings />}
                {store.settingsTab === "notifications" && <NotificationsSettings />}
                {store.settingsTab === "teams" && <TeamsSettings />}
                </div>
                </div>
                <div className="activity_bar__dialog_actions">
                    <Clickable onClick={() => store.cancelSettings()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel">{t("settings_cancel")}</button>
                    </Clickable>
                    <Clickable onClick={() => { if (store.canSaveSettings) store.saveSettings(); }}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" data-dialog-button="main" disabled={!store.canSaveSettings}>{t("settings_save")}</button>
                    </Clickable>
                </div>
            </DialogBox>
        </div>
    );
}, ActivityBarStore);
