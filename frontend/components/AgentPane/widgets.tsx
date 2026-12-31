import React from "react";
import { observer } from "mobx-react-lite";
import { PromptEventStore } from "@/app_store/agent/PromptEvent.generated";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { MrgrAdded, durationLabel, splitMrgrOutput, tokensLabel } from "./c.MrgrAdded";
import { useItemOpen } from "./c.ItemOpen";
import { useOpenAtHit } from "./search/hit";
import { Icon } from "@/components/toolkit/Icon";

// ── Public types ──────────────────────────────────────────────────────────────

export interface ToolWidgetProps {
    item: PromptEventStore;
    index: number;
    isExpanded: boolean;
    toggleExpanded: (index: number) => void;
    onOpenInCode?: (filePath: string) => void;
    onOpenInReview?: (filePath: string) => void;
}

export type ToolWidgetComponent = React.ComponentType<ToolWidgetProps>;

// ── Registry ──────────────────────────────────────────────────────────────────

const widgetRegistry = new Map<string, ToolWidgetComponent>();

// Widgets read the item's fields (mutated in place while a turn streams), so they are observers.
export function registerWidget(toolName: string, widget: ToolWidgetComponent): void {
    widgetRegistry.set(toolName, observer(widget as React.FunctionComponent<ToolWidgetProps>));
}

export function resolveWidget(toolName: string | undefined): ToolWidgetComponent {
    if (toolName) {
        const w = widgetRegistry.get(toolName);
        if (w) return w;
    }
    return DefaultToolWidget;
}

// ── Default widget (fallback: tool name + best one-line summary of its input) ──

const SUMMARY_KEYS = ["description", "command", "url", "query", "pattern", "file_path", "path", "prompt"];

function inputSummary(input: Record<string, unknown> | undefined): string {
    if (!input) return "";
    for (const key of SUMMARY_KEYS) {
        const v = input[key];
        if (typeof v === "string" && v) return v;
    }
    return Object.keys(input).length ? JSON.stringify(input) : "";
}

const DefaultToolWidgetPlain: ToolWidgetComponent = ({ item }) => {
    const summary = (typeof item.content === "string" && item.content) || inputSummary(item.tool_input as Record<string, unknown> | undefined);
    return (
        <div className="agent_pane__item_content agent_pane__tool_widget">
            <span className="agent_pane__tool_widget_label">{item.tool_name || "tool"}</span>
            <span className="agent_pane__tool_widget_path" title={summary}>{summary}</span>
        </div>
    );
};

export const DefaultToolWidget: ToolWidgetComponent = observer(DefaultToolWidgetPlain);

// ── Output (results / diffs, filled in after the call by ACP agents) ───────────

function ToolOutput({ text, chars, openKey, durationMs }: { text: string; chars: number; openKey: string; durationMs?: number }) {
    const [open, toggleOpen] = useItemOpen(openKey);
    useOpenAtHit(text, open, toggleOpen);
    const lines = text.split("\n");
    const isDiff = text.startsWith("--- ");
    return (
        <div className="agent_pane__tool_output">
            <div className="agent_pane__tool_output_toggle" onClick={toggleOpen}>
                <Icon name={open ? "chevron-down" : "chevron-right"} line /> {isDiff ? "diff" : "output"} · {tokensLabel(chars)}{durationMs ? " · " + durationLabel(durationMs) : ""}
            </div>
            <CopyButton className="copy_button--corner copy_button--autohide" text={text} />
            {open && (
                <pre className="agent_pane__tool_output_pre">
                    {isDiff
                        ? lines.map((line, i) => (
                            <div key={i} className={line.startsWith("+") && !line.startsWith("+++") ? "agent_pane__diff_add" : line.startsWith("-") && !line.startsWith("---") ? "agent_pane__diff_del" : undefined}>{line || " "}</div>
                        ))
                        : text}
                </pre>
            )}
        </div>
    );
}

// A tool call: its widget plus, when present, the result and failed state.
export const ToolUse = observer(function ToolUse(props: ToolWidgetProps) {
    const Widget = resolveWidget(props.item.tool_name);
    // `mrgr …` output may end with a block mrgr added after a marker line: shown as its own collapsed line.
    const rawOutput = typeof props.item.tool_output === "string" ? props.item.tool_output : "";
    const [output, added] = isMrgrCommand(props.item) ? splitMrgrOutput(rawOutput) : [rawOutput, ""];
    return (
        <div className={"agent_pane__tool_use" + (props.item.tool_status === "failed" ? " agent_pane__tool_use--failed" : "")}>
            <Widget {...props} />
            {output && <ToolOutput text={output} chars={props.item.tool_output_chars || output.length} openKey={props.item.event_id + ":output"} durationMs={props.item.tool_duration_ms} />}
            {added && <MrgrAdded text={added} chars={added.length} openKey={props.item.event_id + ":added"} />}
        </div>
    );
});

// ── Read widget ───────────────────────────────────────────────────────────────

const ReadWidget: ToolWidgetComponent = ({ item, onOpenInCode }) => {
    const inp = item.tool_input as { file_path?: string; offset?: number; limit?: number } | undefined;
    const filePath = inp?.file_path || item.content;
    const rangeStart = inp?.offset !== undefined ? inp.offset + 1 : null;
    const rangeEnd = rangeStart !== null && inp?.limit !== undefined ? rangeStart + inp.limit - 1 : null;

    return (
        <div
            className={`agent_pane__item_content agent_pane__tool_widget agent_pane__tool_widget--read${onOpenInCode ? " agent_pane__tool_widget--clickable" : ""}`}
            onClick={onOpenInCode ? () => onOpenInCode(filePath) : undefined}
        >
            <span className="agent_pane__tool_widget_label">read</span>
            <span className="agent_pane__tool_widget_path">{filePath}</span>
            {rangeStart !== null && (
                <span className="agent_pane__tool_widget_range">
                    :{rangeStart}{rangeEnd !== null ? `–${rangeEnd}` : "+"}
                </span>
            )}
        </div>
    );
};

// ── Edit widget ───────────────────────────────────────────────────────────────

const EditWidget: ToolWidgetComponent = ({ item, onOpenInReview }) => {
    const inp = item.tool_input as { file_path?: string } | undefined;
    const filePath = inp?.file_path || item.content;

    return (
        <div
            className={`agent_pane__item_content agent_pane__tool_widget agent_pane__tool_widget--edit${onOpenInReview ? " agent_pane__tool_widget--clickable" : ""}`}
            onClick={onOpenInReview ? () => onOpenInReview(filePath) : undefined}
        >
            <span className="agent_pane__tool_widget_label">edit</span>
            <span className="agent_pane__tool_widget_path">{filePath}</span>
        </div>
    );
};

// ── Write widget ──────────────────────────────────────────────────────────────

const WriteWidget: ToolWidgetComponent = ({ item, onOpenInReview }) => {
    const inp = item.tool_input as { file_path?: string } | undefined;
    const filePath = inp?.file_path || item.content;

    return (
        <div
            className={`agent_pane__item_content agent_pane__tool_widget agent_pane__tool_widget--write${onOpenInReview ? " agent_pane__tool_widget--clickable" : ""}`}
            onClick={onOpenInReview ? () => onOpenInReview(filePath) : undefined}
        >
            <span className="agent_pane__tool_widget_label">write</span>
            <span className="agent_pane__tool_widget_path">{filePath}</span>
        </div>
    );
};

// ── Bash widget ───────────────────────────────────────────────────────────────

function bashCommand(item: PromptEventStore): string {
    const raw: unknown = (item.tool_input as { command?: unknown } | undefined)?.command;
    // `||`, not `??`: item.command is "" for tool events. Some agents send argv arrays; a call that is still
    // streaming (or an odd agent) may carry anything, so the result is always a string.
    const fromInput = Array.isArray(raw) ? raw.join(" ") : typeof raw === "string" ? raw : "";
    return fromInput || item.command || item.content || "";
}

function isMrgrCommand(item: PromptEventStore): boolean {
    return item.tool_name === "Bash" && bashCommand(item).trimStart().startsWith("mrgr ");
}

const BashWidget: ToolWidgetComponent = ({ item, index, isExpanded, toggleExpanded }) => {
    const command = bashCommand(item);
    const inp = item.tool_input as { description?: string } | undefined;
    const description = inp?.description;
    const isCollapsible = command.length > 120 || command.includes("\n");
    useOpenAtHit(command, isExpanded || !isCollapsible, () => toggleExpanded(index));

    return (
        <div
            className={`agent_pane__item_content agent_pane__tool_widget agent_pane__tool_widget--bash${isCollapsible ? " agent_pane__item_content--collapsible" : ""}${isCollapsible && !isExpanded ? " agent_pane__item_content--collapsed" : ""}`}
            onClick={isCollapsible ? () => { if (!window.getSelection()?.toString()) toggleExpanded(index); } : undefined}
        >
            {description && (
                <span className="agent_pane__tool_widget_desc">{description}</span>
            )}
            <pre className="agent_pane__tool_widget_cmd">
                {isCollapsible && <span className="agent_pane__tool_widget_caret"><Icon name={isExpanded ? "chevron-down" : "chevron-right"} line /></span>}
                <span className="agent_pane__tool_widget_prompt">$</span>{" "}{command}
            </pre>
            <CopyButton className="copy_button--corner copy_button--autohide" text={command} />
        </div>
    );
};

// ── Grep widget ───────────────────────────────────────────────────────────────

const GrepWidget: ToolWidgetComponent = ({ item }) => {
    const inp = item.tool_input as { pattern?: string; path?: string; glob?: string } | undefined;
    const pattern = inp?.pattern || item.content;
    const inPath = inp?.path;
    const glob = inp?.glob;

    return (
        <div className="agent_pane__item_content agent_pane__tool_widget agent_pane__tool_widget--grep">
            <span className="agent_pane__tool_widget_label">grep</span>
            <code className="agent_pane__tool_widget_path">{pattern}</code>
            {inPath && <span className="agent_pane__tool_widget_meta">{inPath}</span>}
            {glob && <span className="agent_pane__tool_widget_meta">{glob}</span>}
        </div>
    );
};

// ── Glob widget ───────────────────────────────────────────────────────────────

const GlobWidget: ToolWidgetComponent = ({ item }) => {
    const inp = item.tool_input as { pattern?: string; path?: string } | undefined;
    const pattern = inp?.pattern || item.content;
    const inPath = inp?.path;

    return (
        <div className="agent_pane__item_content agent_pane__tool_widget agent_pane__tool_widget--glob">
            <span className="agent_pane__tool_widget_label">glob</span>
            <code className="agent_pane__tool_widget_path">{pattern}</code>
            {inPath && <span className="agent_pane__tool_widget_meta">{inPath}</span>}
        </div>
    );
};

// ── Register built-in widgets ─────────────────────────────────────────────────

registerWidget("Read", ReadWidget);
registerWidget("Edit", EditWidget);
registerWidget("Write", WriteWidget);
registerWidget("Bash", BashWidget);
registerWidget("Grep", GrepWidget);
registerWidget("Glob", GlobWidget);
