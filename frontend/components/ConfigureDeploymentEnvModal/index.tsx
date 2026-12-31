import React, { useCallback, useState, useEffect, useRef } from "react";
import { observer } from "mobx-react-lite";
import { Dialog } from "@/components/toolkit/Dialog";
import { Icon } from "@/components/toolkit/Icon";
import { unsavedGuard, useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import { Clickable } from "@/components/toolkit/Clickable";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";
import type { ProjectStore, DeploymentEnvironmentStore } from "@/app_store/agent";
import { t } from "@/i18n";
import { AgentManageSwitchStore } from "./store";
import { DockerComposeSettings } from "./DockerComposeSettings";
import { DToolSettings } from "./DToolSettings";
import "./s.configure_deploy_env_modal.css";

const ENGINE_OPTIONS = [
    { value: "docker_compose", title: "Docker Compose" },
    { value: "dtool", title: "DTool" },
];

// Engines that let agents act on the server itself (SSH, server setup), not only deploy to it.
const SERVER_ACCESS_ENGINES = ["dtool"];

// An added environment that exists only in the dialog until it is saved: the agent starts checking a stored
// one at once, so its errors would show behind the dialog before the user has filled it in.
type Draft = { id: string; name: string; engine_type: string; vault_id: string | null; engine_settings: Record<string, any> };

// Whether the user put anything into a draft (a cleared field or an unticked box is nothing).
const touched = (d: Omit<Draft, "id">) => !!d.name || d.engine_type !== "docker_compose" || !!d.vault_id
    || Object.values(d.engine_settings).some(v => (Array.isArray(v) ? v.length > 0 : !!v));

function EngineSettings(props: {
    engine: string;
    settings: Record<string, any>;
    onChange: (s: Record<string, any>) => void;
    getMetadata: (settings: Record<string, any>) => Promise<any>;
}) {
    const { engine, settings, onChange, getMetadata } = props;
    if (engine === "docker_compose") return <DockerComposeSettings settings={settings} onChange={onChange} getMetadata={getMetadata} />;
    if (engine === "dtool") return <DToolSettings settings={settings} onChange={onChange} getMetadata={getMetadata} />;
    return null;
}

export const ConfigureDeploymentEnvModal = observer(function ConfigureDeploymentEnvModal(props: {
    project: ProjectStore;
    activeId: string | null;
    onActiveIdChange: (id: string | null) => void;
    onClose: () => void;
}) {
    const { project, activeId, onActiveIdChange, onClose } = props;
    const deployment = project.deployment;
    const [drafts, setDrafts] = useState<Draft[]>([]);
    const draftCount = useRef(0);
    const saving = useRef(false);
    const [saveError, setSaveError] = useState<{ id: string | null; text: string } | null>(null);
    const envs: (DeploymentEnvironmentStore | Draft)[] = [...Object.values(deployment?.envs ?? {}), ...drafts];
    const activeEnv = envs.find(e => e.id === activeId) ?? null;

    const [localName, setLocalName] = useState(activeEnv?.name ?? "");
    const [localEngine, setLocalEngine] = useState(activeEnv?.engine_type ?? "docker_compose");
    const [localVaultId, setLocalVaultId] = useState<string>(activeEnv?.vault_id ?? "");
    const [localSettings, setLocalSettings] = useState<Record<string, any>>(activeEnv?.engine_settings ?? {});

    useEffect(() => {
        setLocalName(activeEnv?.name ?? "");
        setLocalEngine(activeEnv?.engine_type ?? "docker_compose");
        setLocalVaultId(activeEnv?.vault_id ?? "");
        setLocalSettings(activeEnv?.engine_settings ?? {});
        setAgentManageMore(false);
        // Only a draft holds a click that is not on the server yet.
        agentManage.reset(drafts.find(d => d.id === activeId)?.engine_settings.allow_agent_manage);
    }, [activeId, activeEnv?.id]);

    const [agentManage] = useState(() => new AgentManageSwitchStore());
    const [agentManageMore, setAgentManageMore] = useState(false);
    const hasServerAccess = SERVER_ACCESS_ENGINES.includes(localEngine);
    const activeIsDraft = drafts.some(d => d.id === activeId);
    // A new environment starts with off and follows nothing.
    const agentManageNeverSet = !!activeEnv && !activeIsDraft && agentManage.neverSet(activeEnv.engine_settings);
    const agentManageAllowed = !activeIsDraft && activeEnv
        ? agentManage.allowed((activeEnv as DeploymentEnvironmentStore).agents_manage, activeEnv.engine_settings, localSettings)
        : !!agentManage.clicked;
    // Agents may only manage an environment whose vault is marked for them (no vault is fine).
    const localVault = project.vaults[localVaultId];
    const vaultUnmarked = !!localVault && !localVault.agents_allowed;
    // An entry from before that rule: it works as it is until it is changed.
    const worksAsBefore = !activeIsDraft && !!activeEnv && activeEnv.vault_id === localVaultId
        && (activeEnv as DeploymentEnvironmentStore).agents_manage && agentManageAllowed;

    const getMetadata = useCallback((settings: Record<string, any>) => {
        return deployment?.get_engine_metadata(localEngine, settings) ?? Promise.resolve({});
    }, [deployment, localEngine]);

    // Stores what the form shows: a draft stays in the dialog, a stored environment goes to the agent.
    // Returns the drafts with the form applied.
    const activeBootstrapping = !!(activeEnv && "is_bootstrapping" in activeEnv && activeEnv.is_bootstrapping);

    const saveActive = async () => {
        if (!activeEnv) return drafts;
        const settings = agentManage.settingsToSend(localSettings);
        if (!drafts.some(d => d.id === activeEnv.id)) {
            // Nothing to send: the agent refuses changes while a bootstrap runs, and the dialog must still close.
            if (activeBootstrapping && localName === activeEnv.name) return drafts;
            await (activeEnv as DeploymentEnvironmentStore).update_settings(localName, localEngine, localVaultId || null, settings);
            return drafts;
        }
        const next = drafts.map(d => d.id !== activeEnv.id ? d
            : { ...d, name: localName, engine_type: localEngine, vault_id: localVaultId || null, engine_settings: settings });
        setDrafts(next);
        return next;
    };

    const unsaved = drafts.some(d => d.id !== activeId && touched(d))
        || (activeIsDraft && touched({ name: localName, engine_type: localEngine, vault_id: localVaultId, engine_settings: agentManage.settingsToSend(localSettings) }));
    useUnsavedChanges(unsaved);

    // Runs a save or add; a refusal is shown above the buttons and the form stays as it is.
    const attempt = async (save: () => Promise<unknown>) => {
        // The agent answers when it has stored: no second save or add in the meantime.
        if (saving.current) return false;
        saving.current = true;
        setSaveError(null);
        try {
            await save();
            return true;
        } catch (e: any) {
            setSaveError({ id: activeId, text: e?.message ?? String(e) });
            return false;
        } finally {
            saving.current = false;
        }
    };

    const addEnv = async () => {
        if (!await attempt(saveActive)) return;
        const id = `draft-${++draftCount.current}`;
        setDrafts(list => [...list, { id, name: "", engine_type: "docker_compose", vault_id: null, engine_settings: {} }]);
        onActiveIdChange(id);
    };

    const removeEnv = async (id: string) => {
        const remaining = envs.filter(e => e.id !== id);
        if (drafts.some(d => d.id === id)) setDrafts(list => list.filter(d => d.id !== id));
        else if (!await attempt(async () => deployment?.remove_env(id))) return;
        if (id === activeId) onActiveIdChange(remaining[0]?.id ?? null);
    };

    const handleClose = async () => {
        const saved = await attempt(async () => {
            for (const d of await saveActive()) {
                await deployment?.add_env(d.name, d.engine_type, d.vault_id, d.engine_settings);
                // Gone at once: a later failure must not add it twice.
                setDrafts(list => list.filter(x => x.id !== d.id));
            }
        });
        if (saved) onClose();
    };

    // X, Escape, backdrop: a stored environment keeps its edits, a new one is dropped (asked when filled in).
    const dismiss = () => {
        const leave = async () => {
            if (activeIsDraft || await attempt(saveActive)) onClose();
        };
        if (unsaved) unsavedGuard.guardLeave(leave);
        else leave();
    };

    const vaultOptions = [
        { value: "", title: "— None —" },
        ...Object.values(project.vaults).map(v => ({
            value: v.id,
            title: v.name.trim() || "Unnamed vault",
            ...(agentManageAllowed && !v.agents_allowed
                ? { isDisabled: true, note: t("deploy_env_vault_unmarked_option") }
                : {}),
        })),
    ];

    return (
        <Dialog title="Configure Deployment Environments" onClose={dismiss}>
            <div className="configure_deploy_env_modal__body rr-block">
                {envs.length === 0 ? (
                    <div className="configure_deploy_env_modal__empty">
                        <Clickable onClick={addEnv}>
                            <button className="configure_deploy_env_modal__empty_btn">
                                + Add environment
                            </button>
                        </Clickable>
                    </div>
                ) : (
                    <>
                        <div className="configure_deploy_env_modal__tabs_bar">
                            {envs.map(env => (
                                <div
                                    key={env.id}
                                    className={"configure_deploy_env_modal__tab" + (env.id === activeId ? " active" : "")}
                                    onClick={async () => { if (await attempt(saveActive)) onActiveIdChange(env.id); }}
                                >
                                    <span className="configure_deploy_env_modal__tab_label">
                                        {env.name.trim() || "Unnamed"}
                                    </span>
                                    {!("is_bootstrapping" in env && env.is_bootstrapping) && <span
                                        className="configure_deploy_env_modal__tab_close"
                                        onClick={e => { e.stopPropagation(); removeEnv(env.id); }}
                                    ><Icon name="x" line /></span>}
                                </div>
                            ))}
                            <button
                                className="configure_deploy_env_modal__new_tab_btn"
                                onClick={addEnv}
                                title="Add environment"
                            >+</button>
                        </div>

                        {activeEnv && (
                            <div className="configure_deploy_env_modal__form">
                                <div className="configure_deploy_env_modal__field">
                                    <label className="configure_deploy_env_modal__field_label">Name</label>
                                    <TextInput
                                        value={localName}
                                        placeholder="Unnamed"
                                        autoFocus
                                        onChange={v => setLocalName(v)}
                                    />
                                </div>
                                {activeBootstrapping && (
                                    <span className="configure_deploy_env_modal__hint">{t("deploy_bootstrap_locked")}</span>
                                )}
                                <div className="configure_deploy_env_modal__field">
                                    <label className="configure_deploy_env_modal__field_label">Engine</label>
                                    <SelectInput
                                        value={localEngine}
                                        isDisabled={activeBootstrapping}
                                        options={ENGINE_OPTIONS}
                                        onChange={v => { setLocalEngine(v ?? "docker_compose"); setLocalSettings({}); }}
                                    />
                                </div>
                                <div className="configure_deploy_env_modal__field">
                                    <label className="configure_deploy_env_modal__field_label">Vault</label>
                                    <SelectInput
                                        value={localVaultId}
                                        isDisabled={activeBootstrapping}
                                        options={vaultOptions}
                                        onChange={v => setLocalVaultId(v ?? "")}
                                    />
                                </div>
                                <div
                                    className={"configure_deploy_env_modal__engine" + (activeBootstrapping ? " configure_deploy_env_modal__engine--locked" : "")}
                                    {...(activeBootstrapping ? { inert: "" } : {})}
                                >
                                <div className="configure_deploy_env_modal__section_title">
                                    Engine settings
                                </div>
                                <EngineSettings
                                    engine={localEngine}
                                    settings={localSettings}
                                    onChange={setLocalSettings}
                                    getMetadata={getMetadata}
                                />
                                <div>
                                    <label className={"configure_deploy_env_modal__checkbox"
                                        + (vaultUnmarked && !agentManageAllowed ? " configure_deploy_env_modal__checkbox--blocked" : "")}>
                                        <input
                                            type="checkbox"
                                            checked={agentManageAllowed}
                                            disabled={vaultUnmarked && !agentManageAllowed}
                                            onChange={e => agentManage.click(e.target.checked)}
                                        />
                                        <span>
                                            {t("deploy_env_agent_manage")}
                                            <span className="configure_deploy_env_modal__hint">
                                                {t(hasServerAccess ? "deploy_env_agent_manage_hint_server" : "deploy_env_agent_manage_hint")}
                                            </span>
                                            {agentManageNeverSet && (
                                                <span className="configure_deploy_env_modal__hint">
                                                    {t(hasServerAccess ? "deploy_env_agent_manage_unset_server" : "deploy_env_agent_manage_unset")}
                                                </span>
                                            )}
                                            {vaultUnmarked && (
                                                <span className={"configure_deploy_env_modal__hint"
                                                    + (worksAsBefore ? "" : " configure_deploy_env_modal__hint--reason")}>
                                                    {t(worksAsBefore ? "deploy_env_agent_manage_old" : "deploy_env_agent_manage_unmarked")}
                                                </span>
                                            )}
                                        </span>
                                    </label>
                                    {/* Outside the label: a click on it or on the text must not toggle the switch. */}
                                    {hasServerAccess && (
                                        <div className="configure_deploy_env_modal__switch_more">
                                            <button
                                                type="button"
                                                className="configure_deploy_env_modal__more_btn"
                                                aria-expanded={agentManageMore}
                                                onClick={() => setAgentManageMore(v => !v)}
                                            >
                                                {t(agentManageMore ? "agent_pane_show_less" : "agent_pane_show_more")}
                                            </button>
                                            {agentManageMore && t("deploy_env_agent_manage_more").split("\n").map(line => (
                                                <span key={line} className="configure_deploy_env_modal__hint">{line}</span>
                                            ))}
                                        </div>
                                    )}
                                </div>
                                <label className="configure_deploy_env_modal__checkbox">
                                    <input
                                        type="checkbox"
                                        checked={!!localSettings.allow_worktree_deploy}
                                        onChange={e => setLocalSettings({ ...localSettings, allow_worktree_deploy: e.target.checked })}
                                    />
                                    <span>
                                        Allow agent worktree deploys
                                        <span className="configure_deploy_env_modal__hint">
                                            Agents may deploy their own unreviewed work here
                                            (<code>mrgr deployment … deploy --worktree</code>). The deploy runs their files (compose/stack
                                            config, Dockerfiles) outside the agent sandbox, with this environment's secrets.
                                            Enable for disposable test/dev environments only.
                                        </span>
                                    </span>
                                </label>
                                </div>
                            </div>
                        )}
                    </>
                )}
            </div>

            {saveError && saveError.id === activeId && (
                <div className="configure_deploy_env_modal__error" role="alert">{saveError.text}</div>
            )}

            <div className="configure_deploy_env_modal__actions">
                <Clickable onClick={() => unsaved ? unsavedGuard.guardLeave(onClose) : onClose()}>
                    <button className="configure_deploy_env_modal__btn configure_deploy_env_modal__btn--cancel">
                        Cancel
                    </button>
                </Clickable>
                <Clickable onClick={handleClose}>
                    <button data-dialog-button="main" className="configure_deploy_env_modal__btn configure_deploy_env_modal__btn--save">
                        Save
                    </button>
                </Clickable>
            </div>
        </Dialog>
    );
});
