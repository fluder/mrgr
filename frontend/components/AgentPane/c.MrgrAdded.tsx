import React from "react";
import { observer } from "mobx-react-lite";
import { PromptEventStore } from "@/app_store/agent/PromptEvent.generated";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { t } from "@/i18n";
import { useItemOpen } from "./c.ItemOpen";
import { UserText } from "./c.UserText";

// What mrgr itself put in front of the agent: composed prompts and the text it appends to prompts / `mrgr` output.

export const MRGR_MARKER = "[mrgr added]";
const MRGR_MARKER_ESCAPED = "\\[mrgr added]";

// "~1.2k"-style estimate (4 chars per token).
export function tokenEstimate(chars: number): string {
    const n = Math.max(1, Math.round(chars / 4));
    return "~" + (n >= 1000 ? (n / 1000).toFixed(1).replace(/\.0$/, "") + "k" : n);
}

// "~N tokens" ("~1 token") for a plain output line.
export function tokensLabel(chars: number): string {
    const e = tokenEstimate(chars);
    return e + (e === "~1" ? " token" : " tokens");
}

// Run time in short form: 0.8s / 12s / 2m 05s.
export function durationLabel(ms: number): string {
    if (ms < 10000) return (Math.max(ms, 100) / 1000).toFixed(1).replace(/\.0$/, "") + "s";
    const s = Math.round(ms / 1000);
    return s < 60 ? s + "s" : Math.floor(s / 60) + "m " + String(s % 60).padStart(2, "0") + "s";
}

// `▸ mrgr added · ~N tokens`, expands to what was added.
export function MrgrAdded(props: { text: string; chars: number; openKey: string }) {
    const [open, toggleOpen] = useItemOpen(props.openKey);
    return (
        <div className="agent_pane__tool_output">
            <div className="agent_pane__tool_output_toggle" onClick={toggleOpen}>
                {open ? "▾" : "▸"} {t("agent_pane_mrgr_added").replace("{tokens}", tokenEstimate(props.chars))}
            </div>
            <CopyButton className="copy_button--corner copy_button--autohide" text={props.text} />
            {open && <pre className="agent_pane__tool_output_pre">{props.text}</pre>}
        </div>
    );
}

// Output of an `mrgr …` command -> [normal output, what mrgr added after the last marker line].
export function splitMrgrOutput(output: string): [string, string] {
    const lines = output.split("\n");
    const unescape = (ls: string[]) => ls.map(l => (l === MRGR_MARKER_ESCAPED ? MRGR_MARKER : l)).join("\n");
    const at = lines.lastIndexOf(MRGR_MARKER);
    if (at < 0) return [unescape(lines), ""];
    return [unescape(lines.slice(0, at)).replace(/\n$/, ""), unescape(lines.slice(at + 1))];
}

// The "mrgr added" line under a user item that carries `sent` (nothing for old items / nothing added).
export const UserMrgrAdded = observer(function UserMrgrAdded({ item }: { item: PromptEventStore }) {
    if (!item.sent) return null;
    const visible = item.composed ? item.incoming.reduce((n, i) => n + i.text.length, 0) : item.content.length;
    return <MrgrAdded text={item.sent} chars={Math.max(0, item.sent.length - visible)} openKey={item.event_id + ":sent"} />;
});

// A prompt composed by mrgr (inbox, reflection, reminders): own widget, never plain user text.
export const ComposedPrompt = observer(function ComposedPrompt({ item, isExpanded, toggle }: { item: PromptEventStore; isExpanded: boolean; toggle: () => void }) {
    const n = item.incoming.length;
    const title = n > 0 ? t(n === 1 ? "agent_pane_mrgr_inbox_one" : "agent_pane_mrgr_inbox_many").replace("{count}", String(n)) : item.content;
    return (
        <div className="agent_pane__item_content agent_pane__mrgr">
            <div className="agent_pane__mrgr_head">
                <span className="agent_pane__tool_widget_label">mrgr</span>
                <span className="agent_pane__mrgr_title">{title}</span>
            </div>
            {item.incoming.map((m, i) => (
                <div key={i} className="agent_pane__mrgr_item">
                    <div className="agent_pane__mrgr_meta">
                        {[m.sender, [m.task, m.event].filter(Boolean).join(" · "), m.at && new Date(m.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })].filter(Boolean).join(" · ")}
                    </div>
                    <UserText text={m.text} isExpanded={isExpanded} toggle={toggle} />
                </div>
            ))}
        </div>
    );
});
