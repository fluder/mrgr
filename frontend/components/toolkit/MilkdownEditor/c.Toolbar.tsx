import { Icon } from "@/components/toolkit/Icon";
import React from "react";
import { t } from "@/i18n";
import { MilkdownEditorStore, ToolbarAction } from "./store";

const ITEMS: { action: ToolbarAction; label: React.ReactNode; title: Parameters<typeof t>[0] }[] = [
    { action: "heading", label: "H", title: "md_tool_heading" },
    { action: "bold", label: <b>B</b>, title: "md_tool_bold" },
    { action: "italic", label: <i>I</i>, title: "md_tool_italic" },
    { action: "bullet", label: "•", title: "md_tool_bullet" },
    { action: "ordered", label: "1.", title: "md_tool_ordered" },
    { action: "code", label: "</>", title: "md_tool_code" },
    { action: "link", label: <Icon name="link" />, title: "md_tool_link" },
    { action: "table", label: <Icon name="table" />, title: "md_tool_table" },
];

export function MilkdownToolbar(props: { store: MilkdownEditorStore }) {
    const store = props.store;
    return (
        <div className="milkdown_editor__toolbar">
            {ITEMS.map(item => (
                <button
                    key={item.action}
                    className="milkdown_editor__tool_btn"
                    title={t(item.title)}
                    // Keep the editor selection: do not let the button take focus.
                    onMouseDown={e => e.preventDefault()}
                    onClick={() => store.run(item.action)}
                >{item.label}</button>
            ))}
        </div>
    );
}
