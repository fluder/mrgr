import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { TextInput } from "@/components/toolkit/TextInput";
import { t } from "@/i18n";
import { InlineConfirm, RowMenu } from "./c.RowMenu";
import "./s.team_settings.css";

export type MemberRow = {
    id: string; name: string; role: string;
    onChange: (patch: { name?: string; role?: string }) => void;
    onDuplicate: () => void;
    /** Missing for a member that stays: its menu has no Remove. */
    onRemove?: () => void;
    /** Set while the row asks whether to remove the member. */
    ask?: { onConfirm: () => void; onCancel: () => void };
};

// The members of a team: Team settings > General and the setup wizard.
export const MemberRows = observer(function MemberRows(props: { rows: MemberRow[]; onAdd: () => void; disabled?: boolean; disabledTitle?: string }) {
    const { rows, disabled } = props;
    const title = disabled ? props.disabledTitle : undefined;
    return (
        <div className="activity_bar__settings_section">
            <div className="activity_bar__settings_section_title">{t("teams_members")}</div>
            {rows.length === 0 && <div className="teams_settings__empty">{t("teams_no_members")}</div>}
            {rows.map(m => m.ask ? (
                <InlineConfirm key={m.id} name={m.name} onConfirm={m.ask.onConfirm} onCancel={m.ask.onCancel} />
            ) : (
                <div key={m.id} className="team_settings__member_line" data-testid={`member-row-${m.name}`}>
                    <TextInput className="teams_settings__input" testId="member-name" value={m.name} disabled={disabled}
                           onChange={v => m.onChange({ name: v })} />
                    <TextInput className="teams_settings__input" testId="member-role" placeholder={t("teams_role")} value={m.role} disabled={disabled}
                           onChange={v => m.onChange({ role: v })} />
                    <RowMenu testId={`member-menu-${m.name}`} disabled={disabled} onDuplicate={m.onDuplicate} onRemove={m.onRemove}
                        items={m.onRemove ? undefined : [{ title: t("ts_duplicate"), value: "duplicate" }]}
                        onSelect={m.onRemove ? undefined : () => m.onDuplicate()} />
                </div>
            ))}
            <div className="teams_settings__actions teams_settings__actions--left">
                <Clickable onClick={() => { if (!disabled) props.onAdd(); }}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" data-testid="add-member"
                            disabled={disabled} title={title}>+ {t("teams_add_member")}</button>
                </Clickable>
            </div>
        </div>
    );
});
