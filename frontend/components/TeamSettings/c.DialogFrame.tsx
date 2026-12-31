import React from "react";
import { createPortal } from "react-dom";
import { Clickable } from "@/components/toolkit/Clickable";
import { DialogBox } from "@/components/toolkit/Dialog/c.DialogBox";
import "./s.team_settings.css";

// Same frame as the global Settings dialog: title row (optional right side), vertical tabs, content, actions.
export function DialogFrame(props: {
    title: React.ReactNode; right?: React.ReactNode;
    tabs?: [string, string][]; tab?: string; onTab?: (id: string) => void;
    onClose: () => void; actions: React.ReactNode; testId?: string; children: React.ReactNode;
    /** For the key bindings; "dialog" gets Escape through the dialog:close action. */
    component?: string;
    /** The width of the global Settings dialog, not the wider one of the team dialogs. */
    narrow?: boolean;
    /** On the box, for the user's own layout rules. */
    className?: string;
    /** Enter in a one-line field presses the button marked data-dialog-button="main". */
    fieldEnter?: boolean;
}) {
    // Portal to body: inside the agent pane the fixed overlay is covered by the pane's own bottom panels.
    return createPortal(
        <div className="activity_bar__dialog_overlay" data-input-component={props.component ?? "team-settings"} data-input-focus="move" data-testid={props.testId} onMouseDown={props.onClose}>
            <DialogBox fieldEnter={props.fieldEnter} className={"activity_bar__dialog activity_bar__settings_modal" + (props.narrow ? "" : " team_settings__modal") + (props.className ? ` ${props.className}` : "")} onMouseDown={e => e.stopPropagation()}>
                <div className="team_settings__title_row">
                    <div className="activity_bar__dialog_title">{props.title}</div>
                    {props.right}
                </div>
                <div className="activity_bar__settings_layout">
                    {props.tabs && (
                        <div className="activity_bar__settings_tabs">
                            {props.tabs!.map(([id, label]) => (
                                <Clickable key={id} onClick={() => props.onTab?.(id)}>
                                    <button className={"activity_bar__settings_tab" + (props.tab === id ? " active" : "")} data-testid={`tab-${id}`}>{label}</button>
                                </Clickable>
                            ))}
                        </div>
                    )}
                    <div className="activity_bar__dialog_body activity_bar__settings_content activity_bar__settings_content--wide">{props.children}</div>
                </div>
                <div className="activity_bar__dialog_actions">{props.actions}</div>
            </DialogBox>
        </div>,
        document.body
    );
}
