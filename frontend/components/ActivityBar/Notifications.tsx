import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { AppNotification } from "@/app_store/notification";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import "./s.notifications.css";
import { Icon } from "@/components/toolkit/Icon";

function timeAgo(ts: number): string {
    const s = Math.max(0, Date.now() / 1000 - ts);
    if (s < 60) return t("notifications_just_now");
    if (s < 3600) return `${Math.floor(s / 60)}m`;
    if (s < 86400) return `${Math.floor(s / 3600)}h`;
    return `${Math.floor(s / 86400)}d`;
}

const CategoryIcon = ({ category }: { category: string }) => (
    <span className={"notifications__icon notifications__icon--" + category}>
        <Icon name={category === "turn_failed" ? "warning" : category === "handin_ready" ? "arrow-up" : "check"} />
    </span>
);

const Item = observer(({ n, onOpen }: { n: AppNotification; onOpen: () => void }) => (
    <Clickable onClick={onOpen}>
        <button className={"notifications__item" + (n.read_at ? "" : " unread")} data-testid="notification-item">
            <CategoryIcon category={n.category} />
            <span className="notifications__item_text">
                <span className="notifications__item_title">{n.title}</span>
                {n.body && <span className="notifications__item_body">{n.body}</span>}
            </span>
            <span className="notifications__item_time">{timeAgo(n.created_at)}</span>
        </button>
    </Clickable>
));

const BellIcon = ({ size = 1.125 }: { size?: number }) => (
    <svg style={{ width: `${size}rem`, height: `${size}rem` }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
        <path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>
        <path d="M13.73 21a2 2 0 0 1-3.46 0"/>
    </svg>
);

/** Items shared by the desktop popover and the mobile full-screen sheet. */
export const NotificationList = observer(() => {
    const store = appStore.notification;
    return (
        <div className="notifications__list">
            {store.all.length === 0 && <div className="notifications__empty">{t("notifications_empty")}</div>}
            {store.all.map(n => <Item key={n.id} n={n} onOpen={() => store.open(n)} />)}
        </div>
    );
});

const openNotificationSettings = () => {
    appStore.notification.closePanel();
    appStore.state.requestSettings("notifications");
};

export const NotificationBell = observer(() => {
    const store = appStore.notification;
    const unread = store.unreadCount;
    const fresh = store.newCount;
    return (
        <div className="notifications">
            <Clickable onClick={() => store.togglePanel()}>
                <button className="notifications__bell" title={t("notifications_title")} aria-label={t("notifications_title")}>
                    <BellIcon />
                    {fresh > 0 && <span className="notifications__badge">{fresh > 99 ? "99+" : fresh}</span>}
                </button>
            </Clickable>
            {store.isPanelOpen && <>
                <div className="notifications__backdrop" onMouseDown={() => store.closePanel()} />
                <div className="notifications__panel">
                    <div className="notifications__panel_header">
                        <span>{t("notifications_title")}</span>
                        {unread > 0 && (
                            <Clickable onClick={() => store.markAllRead()}>
                                <button className="notifications__link">{t("notifications_mark_all_read")}</button>
                            </Clickable>
                        )}
                    </div>
                    <NotificationList />
                    <div className="notifications__panel_footer">
                        <Clickable onClick={openNotificationSettings}>
                            <button className="notifications__link">{t("notifications_settings")}</button>
                        </Clickable>
                    </div>
                </div>
            </>}
        </div>
    );
});

/** Mobile: full-screen notifications list. Open state is the same isPanelOpen the desktop popover uses. */
export const NotificationSheet = observer(() => {
    const store = appStore.notification;
    if (!store.isPanelOpen) return null;
    const unread = store.unreadCount;
    return (
        <div className="notifications__sheet" role="dialog" aria-label={t("notifications_title")}>
            <div className="notifications__sheet_header">
                <Clickable onClick={() => store.closePanel()}>
                    <button className="notifications__sheet_back" aria-label="Close">
                        <svg style={{ width: "1.25rem", height: "1.25rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                            <polyline points="15 18 9 12 15 6"/>
                        </svg>
                    </button>
                </Clickable>
                <span className="notifications__sheet_title">{t("notifications_title")}</span>
                {unread > 0 && (
                    <Clickable onClick={() => store.markAllRead()}>
                        <button className="notifications__link notifications__sheet_action">{t("notifications_mark_all_read")}</button>
                    </Clickable>
                )}
            </div>
            <NotificationList />
            <div className="notifications__sheet_footer">
                <Clickable onClick={openNotificationSettings}>
                    <button className="notifications__link notifications__sheet_action">{t("notifications_settings")}</button>
                </Clickable>
            </div>
        </div>
    );
});
