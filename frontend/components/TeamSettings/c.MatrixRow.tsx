import React from "react";
import "./s.team_settings.css";

// A row of the models table: the member, then its fields. `label` heads a field on the phone, where the
// row is stacked; a `wide` one takes the whole line.
export function MatrixRow(props: { name: string; cells: { label?: string; node: React.ReactNode; wide?: boolean }[]; testId?: string }) {
    return (
        <tr data-testid={props.testId}>
            <td className="team_settings__models_name">{props.name}</td>
            {props.cells.map((c, i) => (
                <React.Fragment key={i}>
                    {c.label && <td className="team_settings__models_label">{c.label}</td>}
                    <td className={c.wide ? "team_settings__models_wide" : undefined}>{c.node}</td>
                </React.Fragment>
            ))}
        </tr>
    );
}
