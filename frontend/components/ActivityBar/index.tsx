import React from "react";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { ActivityBarStore } from "./store";
import { SettingsModal } from "./SettingsModal";
import { TeamSettingsDialog } from "@/components/TeamSettings";
import { SetupAgentModal } from "./SetupAgentModal";
import { NotificationBell, NotificationSheet } from "./Notifications";
import { Clickable } from "@/components/toolkit/Clickable";
import { DismissBackdrop } from "@/components/toolkit/DismissBackdrop";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { t } from "@/i18n";
import { recorderStore } from "@/recorder/store";
import { replayDebugStore } from "@/components/ReplayDebug/store";
import "./s.activity_bar.css";
import type { Section } from "@/app_store/state";


export const ActivityBar = container((props: {
    store: ActivityBarStore;
    section: Section;
    onSectionChange: (s: Section) => any;
    isAgentOpen: boolean;
    onAgentToggle: () => any;
}) => {
    const store = props.store;
    const account = store.account;
    const websiteButton = React.useRef<HTMLButtonElement>(null);
    const initials = account
        ? account.full_name
            .split(" ")
            .map(w => w[0])
            .join("")
            .slice(0, 2)
            .toUpperCase()
        : "?";

    // On mobile, Agent acts as a full-section tab — suppress Code/Review active state when agent is open
    const sectionActive = !store.isMobile || !store.isAgentOpen;

    // Where the sections can scroll, switch on tap (no click after a swipe) instead of on touch-down.
    const switchOnTouchDown = !store.isShortLandscape;
    // A tap must not take the focus from the editor or terminal, as with switching on touch-down.
    const keepFocus = (e: React.MouseEvent) => { if (store.isShortLandscape) e.preventDefault(); };

    return (
        <aside className="activity_bar">
            {store.selectedProjectId && (
            <nav className="activity_bar__nav" onMouseDown={keepFocus}>
                <Clickable captureTouch={switchOnTouchDown} onClick={() => store.setSection("code")}>
                    <button
                        className={"activity_bar__item" + (sectionActive && store.section === "code" ? " active" : "")}
                        title={t("nav_code")}
                    >
                        <span className="activity_bar__item_label">{t("nav_code")}</span>
                    </button>
                </Clickable>
                <Clickable captureTouch={switchOnTouchDown} onClick={() => store.setSection("review")}>
                    <button
                        className={"activity_bar__item" + (sectionActive && store.section === "review" ? " active" : "")}
                        title={t("nav_review")}
                    >
                        <span className="activity_bar__item_label">{t("nav_review")}</span>
                    </button>
                </Clickable>
                <Clickable captureTouch={switchOnTouchDown} onClick={() => store.setSection("deploy")}>
                    <button
                        className={"activity_bar__item" + (sectionActive && store.section === "deploy" ? " active" : "")}
                        title={t("nav_deploy")}
                    >
                        <span className="activity_bar__item_label">{t("nav_deploy")}</span>
                    </button>
                </Clickable>
                {store.hasTeam && (
                    <Clickable captureTouch={switchOnTouchDown} onClick={() => store.setSection("team")}>
                        <button
                            className={"activity_bar__item" + (sectionActive && store.section === "team" ? " active" : "")}
                            title={t("nav_team")}
                        >
                            <span className="activity_bar__item_label">{t("nav_team")}</span>
                        </button>
                    </Clickable>
                )}
                <div className="activity_bar__separator" />
                <Clickable captureTouch={switchOnTouchDown} onClick={() => store.toggleAgent()}>
                    <button
                        className={"activity_bar__item" + (store.isAgentOpen ? " active" : "")}
                        title={t("nav_agent")}
                    >
                        <span className="activity_bar__item_label">{t("nav_agent")}</span>
                    </button>
                </Clickable>
            </nav>
            )}

            <div className="activity_bar__bottom">
                {!store.isMobile && store.websiteSections.length > 0 && (
                    <Clickable onClick={() => {
                        const button = websiteButton.current!;
                        const bar = button.closest(".activity_bar")!.getBoundingClientRect();
                        store.openWebsiteMenu(bar.right + 8, button.getBoundingClientRect().bottom);
                    }}>
                        <button
                            ref={websiteButton}
                            className={"activity_bar__website_btn" + (store.websiteMenu.isVisible ? " activity_bar__website_btn--open" : "")}
                            title={t("website_menu_label")}
                            aria-label={t("website_menu_label")}
                        >
                            <svg style={{ width: "1.1875rem", height: "1.1875rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
                                <circle cx="12" cy="12" r="10"/>
                                <line x1="12" y1="16" x2="12" y2="12"/>
                                <line x1="12" y1="8" x2="12.01" y2="8"/>
                            </svg>
                        </button>
                    </Clickable>
                )}
                <ContextMenu store={store.websiteMenu} options={store.websiteMenu.options ?? []} />
                {!store.isMobile && <NotificationBell />}
                <Clickable onClick={() => store.toggleAccountMenu()}>
                    <button
                        className="activity_bar__account_btn"
                        aria-label={t("account_menu_label")}
                    >
                        <span className="activity_bar__avatar">{initials}</span>
                        {store.isMobile && store.unreadNotifications > 0 && (
                            <span className="activity_bar__avatar_badge" data-testid="avatar-unread-badge">
                                {store.unreadNotifications > 99 ? "99+" : store.unreadNotifications}
                            </span>
                        )}
                    </button>
                </Clickable>

                <DismissBackdrop className="activity_bar__account_backdrop" open={store.isAccountMenuOpen} onDismiss={() => store.closeAccountMenu()} />
                <div className="activity_bar__account_dropdown" data-open={store.isAccountMenuOpen}>
                    <div className="activity_bar__account_menu">
                        <div className="activity_bar__account_info">
                            <div className="activity_bar__account_info_row">
                                <div className="activity_bar__account_info_text">
                                    <span className="activity_bar__account_name">{account?.full_name}</span>
                                    <span className="activity_bar__account_email">{account?.email}</span>
                                </div>
                                <Clickable onClick={() => store.refreshApp()}>
                                    <button className="activity_bar__refresh_btn" title="Refresh app">
                                        <svg style={{ width: "0.9375rem", height: "0.9375rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                                            <polyline points="23 4 23 10 17 10"/>
                                            <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>
                                        </svg>
                                    </button>
                                </Clickable>
                                {recorderStore.recording ? (
                                    <Clickable onClick={() => { store.closeAccountMenu(); replayDebugStore.openDebug(); }}>
                                        <button className="activity_bar__refresh_btn" title={t("replay_debug_button")} aria-label={t("replay_debug_button")}>
                                            <svg style={{ width: "0.9375rem", height: "0.9375rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                                                <path d="M8 6l1.5 1.5M16 6l-1.5 1.5"/>
                                                <rect x="8" y="8" width="8" height="12" rx="4"/>
                                                <path d="M4 13h4M16 13h4M5 7l3 3M19 7l-3 3M5 19l3-3M19 19l-3-3"/>
                                            </svg>
                                        </button>
                                    </Clickable>
                                ) : (
                                <Clickable onClick={() => window.open(window.location.href, '_blank', 'toolbar=0,location=0,menubar=0,width=' + window.screen.availWidth + ',height=' + window.screen.availHeight)}>
                                    <button className="activity_bar__refresh_btn activity_bar__new_window_btn" title="Open in new window">
                                        <svg style={{ width: "0.9375rem", height: "0.9375rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                                            <rect x="3" y="3" width="18" height="18" rx="2"/>
                                            <path d="M9 3v18"/>
                                        </svg>
                                    </button>
                                </Clickable>
                                )}
                                            </div>
                        </div>
                        <div className="activity_bar__account_divider" />
                        {store.isMobile && <>
                            <Clickable onClick={() => store.openNotifications()}>
                                <button className="activity_bar__project_menu_item activity_bar__notifications_menu_item">
                                    <span>{t("notifications_title")}</span>
                                    {store.unreadNotifications > 0 && (
                                        <span className="activity_bar__notifications_menu_count">
                                            {store.unreadNotifications > 99 ? "99+" : store.unreadNotifications}
                                        </span>
                                    )}
                                </button>
                            </Clickable>
                            <div className="activity_bar__account_divider" />
                        </>}
                        {store.projects.length === 0 && (
                            <div className="activity_bar__project_menu_empty">{t("account_no_projects")}</div>
                        )}
                        {store.menuProjects.map(project => (
                            <Clickable key={project.id} onClick={() => store.selectProject(project.id)}>
                                <button className={"activity_bar__project_menu_item" + (store.selectedProjectId === project.id ? " active" : "")}>
                                    {project.name}
                                </button>
                            </Clickable>
                        ))}
                        {store.selectedProjectId && (
                            <Clickable onClick={() => store.closeProject()}>
                                <button className="activity_bar__project_menu_close">
                                    {t("account_close_project")}
                                </button>
                            </Clickable>
                        )}
                        <div className="activity_bar__account_divider" />
                        <Clickable onClick={() => store.openSettingsModal()}>
                            <button className="activity_bar__settings_btn">{t("account_settings")}</button>
                        </Clickable>
                        {(window as any).config?.website_enabled && (
                            <Clickable onClick={() => window.location.assign("/account")}>
                                <button className="activity_bar__settings_btn">{t("account_page")}</button>
                            </Clickable>
                        )}
                        <Clickable onClick={() => store.openSetupAgentModal()}>
                            <button className="activity_bar__settings_btn">{t("account_setup_agent")}</button>
                        </Clickable>
                        {store.isMobile && store.websiteSections.length > 0 && <>
                            <div className="activity_bar__account_divider" />
                            <div className="activity_bar__menu_caption">{t("website_menu_label")}</div>
                            {store.websiteSections.map(section => (
                                <Clickable key={section.anchor} onClick={() => store.openWebsiteSection(section.anchor)}>
                                    <button className="activity_bar__settings_btn">{section.title}</button>
                                </Clickable>
                            ))}
                            <div className="activity_bar__account_divider" />
                        </>}
                        <Clickable onClick={() => store.signOut()}>
                            <button className="activity_bar__sign_out">{t("account_sign_out")}</button>
                        </Clickable>
                    </div>
                </div>
            </div>

            {store.isMobile && <NotificationSheet />}

            <SettingsModal store={store} />

            {store.teamSettingsId && (
                <TeamSettingsDialog teamId={store.teamSettingsId} onBack={store.backToSettings} onClose={store.closeTeamSettings}
                                    onPersonas={store.openTeamPersonas} />
            )}

            <SetupAgentModal store={store} />

        </aside>
    );
}, ActivityBarStore);
