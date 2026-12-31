import React from "react";
import { observer } from "mobx-react-lite";
import { SelectInput } from "@/components/toolkit/SelectInput";
import type { HarnessStore } from "@/app_store/agent/Harness.generated";
import { t } from "@/i18n";

// The agent of a member: the installed ones after `emptyTitle` (value "").
export const AgentSelect = observer(function AgentSelect(props: {
    harnesses: Record<string, HarnessStore>; value: string; emptyTitle?: string; testId: string; isDisabled?: boolean; onChange: (v: string) => void;
}) {
    const { harnesses, emptyTitle } = props;
    return (
        <SelectInput className="teams_settings__select_input" testId={props.testId} value={props.value} isDisabled={props.isDisabled}
                onChange={v => props.onChange(v ?? "")}
                options={[...(emptyTitle ? [{ value: "", title: emptyTitle }] : []), ...Object.entries(harnesses).map(([id, h]) => ({ value: id, title: h.info.name }))]} />
    );
});

// The model of an agent. Without `emptyTitle` the field shows what the agent uses as chosen; it is saved only on a
// pick. With it, "" is a choice of its own, listed first.
export const ModelSelect = observer(function ModelSelect(props: {
    harness: HarnessStore | null | undefined; model: string; emptyTitle?: string; testId: string; isDisabled?: boolean; onChange: (v: string) => void;
}) {
    const { harness, model, emptyTitle } = props;
    const status = harness?.status;
    const loading = status === "unknown" || status === "checking";
    // Only a successful check vouches for it: a later failed one keeps the old value.
    const current = status === "ready" && !emptyTitle ? harness?.current_model ?? "" : "";
    const shown = model || current;
    const options = (harness?.models ?? []).map(o => ({ value: o.value, title: o.name }));
    for (const value of [current, model]) {
        if (value && !options.some(o => o.value === value)) options.push({ value, title: value });
    }
    if (emptyTitle) options.unshift({ value: "", title: emptyTitle });
    const failed = status === "error" || status === "unauthenticated";
    const title = options.find(o => o.value === shown)?.title
        ?? t(failed && !options.length ? "settings_model_unavailable" : "teams_default");
    const label = loading ? (
        <>
            <span className="agent_pane__tab_spinner agent_pane__model_spinner" />
            {t("settings_model_loading")}
        </>
    ) : title;
    return (
        <SelectInput className="teams_settings__select_input" testId={props.testId} value={shown}
                isDisabled={props.isDisabled || !harness || loading || !options.length}
                onChange={v => props.onChange(v ?? "")}
                valueContent={label} options={options} />
    );
});
