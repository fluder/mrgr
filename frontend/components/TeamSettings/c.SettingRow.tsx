import React from "react";
import { t } from "@/i18n";
import type { SettingDecl } from "./declaration";
import { TextInput } from "@/components/toolkit/TextInput";

// One setting row: name + description, value, unit. A changed value is marked and has a reset button;
// in a member's view `note` says which team value an override replaces. `error` is the backend's message for the row.
export function SettingRow(props: {
    decl: Pick<SettingDecl, "name" | "desc" | "unit">; value: number; onChange?: (v: number) => void;
    marked?: boolean; muted?: boolean; note?: string; onReset?: () => void; resetTitle?: string; error?: string; disabled?: boolean; testId?: string;
}) {
    const { decl } = props;
    return (
        <div className={"team_settings__row" + (props.marked ? " team_settings__row--changed" : "") + (props.muted ? " team_settings__row--muted" : "") + (props.disabled ? " team_settings__row--disabled" : "")}
             data-testid={props.testId && `row-${props.testId}`}>
            <div className="team_settings__row_text">
                <div className="team_settings__row_name">{decl.name}</div>
                {decl.desc && <div className="teams_settings__hint">{decl.desc}</div>}
                {props.note && <div className="team_settings__row_note">{props.note}</div>}
                {props.error && <div className="teams_settings__error" data-testid={props.testId && `error-${props.testId}`}>{props.error}</div>}
            </div>
            <TextInput className="activity_bar__settings_number_input team_settings__num" testId={props.testId}
                   disabled={props.disabled} value={String(props.value)} onChange={v => props.onChange?.(Math.max(0, parseInt(v) || 0))} />
            <span className="teams_settings__hint">{decl.unit}</span>
            {props.onReset ? (
                <button className="team_settings__reset" title={props.resetTitle ?? t("ts_reset")} data-testid={props.testId && `reset-${props.testId}`}
                        onClick={props.onReset}>↺</button>
            ) : <span />}
        </div>
    );
}
