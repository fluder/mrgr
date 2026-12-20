import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import "./s.md_mode_toggle.css";

/** Raw / Preview (/ Edit) buttons for markdown files, shown inside a floating editor overlay. */
export const MdModeToggle = (props: {
    previewActive: boolean;
    onRaw: () => void;
    onPreview: () => void;
    editActive?: boolean;
    onEdit?: () => void;
    editLabel?: string;
}) => {
    const { previewActive, editActive = false } = props;
    return (
        <>
            <Clickable onClick={props.onRaw}>
                <button className={"md_mode_btn" + (!previewActive && !editActive ? " md_mode_btn--active" : "")}>
                    Raw
                </button>
            </Clickable>
            <Clickable onClick={props.onPreview}>
                <button className={"md_mode_btn" + (previewActive ? " md_mode_btn--active" : "")}>
                    Preview
                </button>
            </Clickable>
            {props.onEdit && (
                <Clickable onClick={props.onEdit}>
                    <button className={"md_mode_btn" + (editActive ? " md_mode_btn--active" : "")}>
                        {props.editLabel ?? "Edit"}
                    </button>
                </Clickable>
            )}
        </>
    );
};
