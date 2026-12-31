import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { ContextMenuStore, ContextMenuOption } from "@/components/toolkit/ContextMenu/store";
import { t } from "@/i18n";
import "./s.team_settings.css";
import { Icon } from "@/components/toolkit/Icon";

// Small muted "⋯" button at the end of a list row; opens the toolkit context menu with Duplicate / Remove.
// Optional items/onSelect replace the default two options (used e.g. by the dashboard with a single "Delete").
export const RowMenu = observer(function RowMenu(props: {
    onDuplicate?: () => void; onRemove?: () => void; testId?: string;
    items?: ContextMenuOption[]; onSelect?: (value: string) => void; disabled?: boolean;
    // Outlines the button (and marks it aria-current) while what one of its entries opens is on screen.
    active?: boolean;
}) {
    const [menu] = React.useState(() => new ContextMenuStore());
    const open = (e: React.MouseEvent<HTMLButtonElement>) => {
        const r = e.currentTarget.getBoundingClientRect();
        menu.show(r.right - 110, r.bottom + 2,
            props.items ?? [{ title: t("ts_duplicate"), value: "duplicate" }, { title: t("ts_remove"), value: "remove" }],
            v => {
                if (props.onSelect) props.onSelect(v);
                else (v === "duplicate" ? props.onDuplicate : props.onRemove)?.();
            });
    };
    return (
        <>
            <button className={`team_settings__more${props.active ? " team_settings__more--active" : ""}`} aria-current={props.active || undefined} title={t("ts_actions")} data-testid={props.testId} disabled={props.disabled} onClick={open}><Icon name="more" line /></button>
            <ContextMenu store={menu} options={menu.options ?? []} />
        </>
    );
});

// The row turns into this question (no separate window).
export function InlineConfirm(props: { name: string; onConfirm: () => void; onCancel: () => void }) {
    return (
        <div className="team_settings__ask" data-testid="inline-confirm">
            <span className="team_settings__ask_text">{t("ts_remove_ask").replace("{name}", props.name)}</span>
            <Clickable onClick={props.onConfirm}><button className="team_settings__ask_btn team_settings__ask_btn--danger" data-testid="inline-confirm-yes">{t("ts_remove")}</button></Clickable>
            <Clickable onClick={props.onCancel}><button className="team_settings__ask_btn">{t("settings_cancel")}</button></Clickable>
        </div>
    );
}
