import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import "./s.view_banner.css";

/** The line on top of the file tree that says it does not show the branch (an overlay, the vault);
 *  a click goes back to the branch. */
export function ViewBanner(props: { text: string; onClick: () => void }) {
    return (
        <Clickable onClick={props.onClick}>
            <div className="view_banner" role="status" title={t("overlay_banner_hint")}>{props.text}</div>
        </Clickable>
    );
}
