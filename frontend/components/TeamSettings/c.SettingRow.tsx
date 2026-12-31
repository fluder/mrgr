import React from "react";
import { t } from "@/i18n";
import type { SettingDecl } from "./declaration";
import { TextInput } from "@/components/toolkit/TextInput";
import { Icon } from "@/components/toolkit/Icon";

// One setting row: name + description, value, unit. A changed value is marked and has a reset button;
// in a member's view `note` says which team value an override replaces. `error` is the backend's message for the row.
// The field keeps what is typed (also nothing) until it is left; `onChange` gets whole numbers only, and null while
// the field holds none: the owner then goes back to the saved value.
export function SettingRow(props: {
    decl: Pick<SettingDecl, "name" | "desc" | "unit">; value: number; onChange?: (v: number | null) => void;
    marked?: boolean; muted?: boolean; note?: string; onReset?: () => void; resetTitle?: string; error?: string; disabled?: boolean; testId?: string;
}) {
    const { decl } = props;
    const [typed, setTyped] = React.useState<string | null>(null);
    const change = (text: string) => {
        setTyped(text);
        props.onChange?.(/^\s*\d+\s*$/.test(text) ? Number(text) : null);
    };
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
                   disabled={props.disabled} value={typed ?? String(props.value)} onChange={change} onBlur={() => setTyped(null)} />
            <span className="teams_settings__hint">{decl.unit}</span>
            {props.onReset ? (
                <button className="team_settings__reset" title={props.resetTitle ?? t("ts_reset")} data-testid={props.testId && `reset-${props.testId}`}
                        onClick={() => { setTyped(null); props.onReset!(); }}><Icon name="reset" line /></button>
            ) : <span />}
        </div>
    );
}
