import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import "./s.collapse_all_button.css";


// The small collapse-all action used in pane headers: the tree in Code, the change sets in Review and Team.
export function CollapseAllButton(props: { title: string; onClick: () => void; disabled?: boolean; testId?: string }) {
    return (
        <Clickable onClick={props.onClick}>
            <button className="collapse_all_button" disabled={props.disabled} title={props.title} aria-label={props.title} data-testid={props.testId}><Icon name="square-minus" /></button>
        </Clickable>
    );
}
