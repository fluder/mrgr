import React, { useEffect } from "react";
import { observer } from "mobx-react-lite";
import { Icon } from "@/components/toolkit/Icon";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { AgentToolsStore, type ToolCardItem } from "./store";
import { ToolCard, useSeen, type CardMotion } from "./c.ToolCard";

type TextItem = Exclude<ToolCardItem, { kind: "browser" }>;

const isLogRead = (card: TextItem) => card.kind === "process" && card.source.name.startsWith("Logs");

// The last lines, newest at the bottom. Kept out of session recordings, as the terminal and the log pane are.
const CardText = observer(function CardText(props: { store: AgentToolsStore; card: TextItem }) {
    const { store, card } = props;
    const ref = useSeen(store, card.id);
    const seen = store.pageVisible && store.seen.has(card.id);
    useEffect(() => {
        if (seen) return store.watchLines(card);
    }, [store, card.source, seen]);
    // A deploy can be silent for seconds before its first line: the box says so meanwhile.
    const starting = card.kind === "process" && !isLogRead(card) && !card.source.is_finished && card.source.output_lines.length === 0;
    return (
        <span className={`agent_tools__text agent_tools__text--${card.kind} rr-block`} ref={ref}>
            {starting && <span className="agent_tools__line">{t("agent_tools_starting")}</span>}
            {store.lines.get(card.id)?.map((html, i) => <span key={i} className="agent_tools__line" dangerouslySetInnerHTML={{ __html: html || "&nbsp;" }} />)}
        </span>
    );
});

const DeployState = observer(function DeployState(props: { card: Extract<TextItem, { kind: "process" }>; folded: boolean }) {
    const process = props.card.source;
    const state = !process.is_finished ? "running" : process.ok ? "passed" : "failed";
    const label = t(`agent_tools_${state}`);
    return (
        <span className={`agent_tools__state agent_tools__state--${state}`} title={label} aria-label={label}>
            {state === "running" ? <span className="agent_tools__dot" /> : <Icon name={state === "passed" ? "check" : "x"} />}
            {!props.folded && label}
        </span>
    );
});

// "Deploy: api @ staging (worktree 1a2b3c4d)" reads "api · staging": the service first, as the end is what gets
// cut. The worktree is left to the tooltip.
function processName(name: string): { short: string; worktree: string } {
    const match = name.match(/^[^:]+: (.+?) @ (.+?)( \(worktree [^)]*\))?$/);
    return match ? { short: `${match[1]} · ${match[2]}`, worktree: match[3] ?? "" } : { short: name, worktree: "" };
}

export const TextCard = observer(function TextCard(props: { store: AgentToolsStore; card: TextItem; folded: boolean; motion?: CardMotion }) {
    const { store, card, folded } = props;
    const shell = { store, id: card.id, motion: props.motion };
    const open = () => appStore.state.requestDeployTool(card.kind, card.id);
    const text = <CardText store={store} card={card} />;
    if (card.kind === "terminal") {
        return <ToolCard {...shell} icon="terminal" name={card.source.name || card.id} folded={folded} onClick={open}>{text}</ToolCard>;
    }
    const isLog = isLogRead(card);
    const { short, worktree } = processName(card.source.name);
    const name = isLog ? t("agent_tools_log").replace("{name}", short) : short;
    return (
        <ToolCard {...shell} icon={isLog ? "file" : "arrow-up"} name={name} title={name + worktree}
                  folded={folded} onClick={open} state={isLog ? undefined : <DeployState card={card} folded={folded} />}>
            {text}
        </ToolCard>
    );
});
