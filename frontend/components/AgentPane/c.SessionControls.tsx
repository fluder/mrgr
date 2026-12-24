import React from "react";
import { observer } from "mobx-react-lite";
import { SelectInput, SelectInputOption, SelectInputSubmenu } from "@/components/toolkit/SelectInput";
import type { AgentPaneStore } from "./store";
import { appStore } from "@/app_store";
import { t, TranslationKey } from "@/i18n";

// Localize the effort levels we know; agents may report others (pi: off/minimal), shown as-is.
const EFFORT_LABELS: Record<string, TranslationKey> = {
    low: "settings_claude_effort_low",
    medium: "settings_claude_effort_medium",
    high: "settings_claude_effort_high",
    max: "settings_claude_effort_max",
};

// Action row in the backend picker; never stored as a backend value.
const CONFIGURE_AGENTS = "__configure_agents__";

const effortLabel = (value: string, name: string) => (EFFORT_LABELS[value] ? t(EFFORT_LABELS[value]) : name);

// Backend picker + combined model picker (effort lives in its submenu) for the active tab.
export const SessionControls = observer(function SessionControls(props: {
    store: AgentPaneStore;
}) {
    const { store } = props;
    const id = store.activeTabId;
    if (!id) return null;

    const session = store.activeSession;
    const settings = store.tabSettingsFor(id);
    const loading = session?.options_loading ?? false;
    const error = store.backendErrors.get(id) ?? session?.options_error ?? null;
    // Switching backend restarts the agent; model/effort would only apply to the next turn anyway.
    const locked = store.settingsLocked;

    const installed = Object.values(appStore.agent.session?.harnesses?.installed ?? {}).map(h => h.info);
    const backendOptions: SelectInputOption[] = [
        ...installed.map(info => ({ value: info.id, title: info.name || info.id })),
        { value: CONFIGURE_AGENTS, title: t("agent_configure_agents") },
    ];
    const onBackendChange = (backend: string | null) => {
        if (backend === CONFIGURE_AGENTS) appStore.state.requestSettings("agents");
        else if (backend && backend !== settings.backend) store.changeSessionBackend(id, backend);
    };

    // Until this tab's engine reports its own lists, fall back to what the catalog probe found.
    const harness = settings.backend ? appStore.agent.session?.harnesses?.installed[settings.backend] : undefined;
    const models = session?.available_models?.length ? session.available_models : (harness?.models ?? []);
    const currentModelName = session?.current_model && !settings.model
        ? (models.find(m => m.value === session.current_model)?.name ?? session.current_model)
        : null;
    // The agent may already list its own "Default (recommended)" entry; don't wrap it again.
    const defaultModelTitle = currentModelName && !/^default\b/i.test(currentModelName)
        ? `${t("settings_claude_model_default")} (${currentModelName})`
        : currentModelName ?? t("settings_claude_model_default");
    const modelOptions: SelectInputOption[] = [
        { value: "", title: defaultModelTitle },
        ...models.map(m => ({
            value: m.value,
            title: m.name,
            group: m.group,
            // Show the raw id when it differs from the label, so search by id is discoverable.
            hint: m.name !== m.value ? m.value : undefined,
        })),
    ];
    // Keep a persisted model selectable/visible even if the agent no longer lists it.
    if (settings.model && !modelOptions.some(o => o.value === settings.model)) {
        modelOptions.push({ value: settings.model, title: settings.model });
    }

    const efforts = session?.available_efforts?.length ? session.available_efforts : (harness?.efforts ?? []);
    const defaultEffortTitle = session?.current_effort && !settings.effort
        ? `${t("settings_claude_effort_default")} (${effortLabel(session.current_effort, session.current_effort)})`
        : t("settings_claude_effort_default");
    const effortOptions: SelectInputOption[] = [
        { value: "", title: defaultEffortTitle },
        ...efforts.map(e => ({ value: e.value, title: effortLabel(e.value, e.name) })),
    ];
    const submenus: SelectInputSubmenu[] = efforts.length > 0 ? [{
        key: "effort",
        title: t("settings_claude_effort"),
        value: settings.effort ?? "",
        options: effortOptions,
        onChange: (effort) => store.updateSessionSettings(id, { effort: effort || null }),
    }] : [];

    const modelTitle = modelOptions.find(o => o.value === (settings.model ?? ""))?.title ?? settings.model;
    const effortTitle = efforts.length > 0 && settings.effort
        ? effortOptions.find(o => o.value === settings.effort)?.title ?? settings.effort
        : null;
    const modelLabel = loading && !models.length
        ? t("settings_model_loading")
        : effortTitle ? `${modelTitle} · ${effortTitle}` : modelTitle;

    return (
        <>
            <SelectInput
                className="agent_pane__control agent_pane__control--backend"
                placement="top"
                value={settings.backend}
                options={backendOptions}
                placeholder={t("agents_settings_select_placeholder")}
                onChange={onBackendChange}
                isDisabled={locked}
                tooltip={t("agent_backend")}
                searchable
                searchPlaceholder={t("agent_backend_search")}
            />
            {settings.backend && <SelectInput
                className={"agent_pane__control agent_pane__control--model" + (error ? " agent_pane__control--error" : "")}
                placement="top"
                value={settings.model ?? ""}
                options={modelOptions}
                valueContent={modelLabel}
                submenus={submenus}
                onChange={(model) => store.updateSessionSettings(id, { model: model || null })}
                isDisabled={locked}
                tooltip={error ?? t("settings_claude_model")}
                searchable
                searchPlaceholder={t("settings_model_search")}
                emptyText={loading ? t("settings_model_loading") : t("settings_model_none")}
                allowCustom
                customTitle={(q) => `${t("settings_model_custom")} ${q}`}
            />}

        </>
    );
});
