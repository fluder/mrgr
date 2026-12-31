import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { useDismissEscape } from "@/components/toolkit/DismissBackdrop";
import { unsavedGuard } from "@/components/toolkit/UnsavedGuard";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { SelectInput, SelectInputOption } from "@/components/toolkit/SelectInput";
import { appStore } from "@/app_store";
import { isTouchDevice } from "@/utils/device";
import { isUnknownAgentCall } from "@/app_store/rpc_error";
import { AgentEnvEditor } from "./AgentEnvEditor";
import { AgentAuthModal, loginPictureSize } from "./AgentAuthModal";
import type { HarnessStore } from "@/app_store/agent/Harness.generated";
import { t } from "@/i18n";
import { Icon } from "@/components/toolkit/Icon";

// One line under the agent's name, from the catalog's background probe. Always takes its line, also
// with nothing to say yet, so the row does not grow when the status arrives.
function HarnessStatus(props: { status: string; message: string | null; modelCount: number }) {
    const { status, message, modelCount } = props;
    if (status === "checking" || status === "authenticating") {
        return (
            <span className="activity_bar__agents_status">
                <span className="activity_bar__agents_spinner" />
                {t(status === "checking" ? "agents_settings_checking" : "agents_settings_authenticating")}
            </span>
        );
    }
    if (status === "unauthenticated" || status === "error") {
        return (
            <span className={"activity_bar__agents_status activity_bar__agents_status--" + status} title={message ?? undefined}>
                {t(status === "unauthenticated" ? "agents_settings_unauthenticated" : "agents_settings_error")}
                {message ? `: ${message}` : ""}
            </span>
        );
    }
    if (status === "ready") {
        return (
            <span className="activity_bar__agents_status activity_bar__agents_status--ready">
                {modelCount > 0 ? t("agents_settings_ready_models").replace("{count}", String(modelCount)) : t("agents_settings_ready")}
            </span>
        );
    }
    return <span className="activity_bar__agents_status">&nbsp;</span>;
}

// The agent holds the login, so this stays true across a reload and in every open page.
function loginRunning(harness: HarnessStore): boolean {
    return harness.status === "authenticating" || !!harness.auth_terminal?.is_alive;
}

// Authenticate runs the agent's default method; the arrow lists the others (e.g. API key vs ChatGPT).
// The arrow is disabled rather than absent without others: the methods arrive after the row does.
// Env-var and API-key methods aren't run when picked: that opens the env editor with the variables added.
// A key method names no variable, so it is the agent's API key from the catalog.
const AuthButton = observer(function AuthButton(props: {
    harness: HarnessStore;
    disabled: boolean;
    onAuth: (methodId?: string) => void;
    onEnvVars: (vars: string[]) => void;
    onOpen: () => void;
    onCancel: () => void;
}) {
    const { harness, disabled, onAuth, onEnvVars, onOpen, onCancel } = props;
    const methods = harness.auth_methods.filter(m => m.type === "terminal" || m.type === "agent" || m.type === "env_var");
    const [open, setOpen] = React.useState(false);
    const ref = React.useRef<HTMLDivElement>(null);
    React.useEffect(() => {
        if (!open) return;
        const close = (e: PointerEvent) => {
            if (!ref.current?.contains(e.target as Node)) setOpen(false);
        };
        document.addEventListener("pointerdown", close, { capture: true });
        return () => document.removeEventListener("pointerdown", close, { capture: true });
    }, [open]);
    // A running login replaces the menu, so there is nothing for Escape to close then.
    useDismissEscape(open && !loginRunning(harness), () => setOpen(false));

    const pick = (methodId?: string) => {
        setOpen(false);
        const method = harness.auth_methods.find(m => m.id === methodId);
        const keys = harness.info.env_vars.filter(v => v.kind === "api_key");
        const key = (keys.find(v => v.sufficient) ?? keys[0])?.name;
        if (method?.type === "env_var") onEnvVars(method.vars);
        else if (method?.setup === "api-key" && key) onEnvVars([key]);
        else onAuth(methodId);
    };

    // While a login runs its window can be reopened or the login cancelled.
    if (loginRunning(harness)) {
        return (
            <>
                <Clickable onClick={onOpen}>
                    <button className="activity_bar__ssh_key_use" title={t("agents_settings_login_open_title")}>{t("agents_settings_login_open")}</button>
                </Clickable>
                <Clickable onClick={onCancel}>
                    <button className="activity_bar__ssh_key_use" title={t("agents_auth_cancel")}>{t("agents_settings_login_cancel")}</button>
                </Clickable>
            </>
        );
    }

    return (
        <div className="activity_bar__agents_auth" ref={ref}>
            <Clickable onClick={() => pick()}>
                <button className="activity_bar__ssh_key_use activity_bar__agents_auth_main" disabled={disabled}>
                    {t("agents_settings_authenticate")}
                </button>
            </Clickable>
            <Clickable onClick={() => setOpen(!open)}>
                <button className="activity_bar__ssh_key_use activity_bar__agents_auth_more" disabled={disabled || methods.length < 2} title={t("agents_settings_auth_methods")}><Icon name="chevron-down" line /></button>
            </Clickable>
            {open && (
                <div className="activity_bar__agents_auth_menu">
                    {methods.map(m => (
                        <Clickable key={m.id} onClick={() => pick(m.id)}>
                            <div className="activity_bar__agents_auth_option" title={m.description ?? undefined}>
                                <span className="activity_bar__agents_auth_option_name">{m.name}</span>
                                {m.id === harness.default_auth_method && (
                                    <span className="activity_bar__agents_auth_option_hint">{t("agents_settings_auth_default")}</span>
                                )}
                                {m.setup === "api-key" && m.id !== harness.default_auth_method && (
                                    <span className="activity_bar__agents_auth_option_hint">{t("agents_settings_auth_needs_key")}</span>
                                )}
                                {m.type === "env_var" && (
                                    <span className="activity_bar__agents_auth_option_hint">{m.vars.join(", ") || t("agents_settings_auth_env")}</span>
                                )}
                            </div>
                        </Clickable>
                    ))}
                </div>
            )}
        </div>
    );
});

export const AgentsSettings = () => <AgentList />;

// The installed agents with their rows, and the Install agent select: Settings > Agents and the setup wizard.
// `offer`: ids that get a row also while not installed, with Install; these rows stand first. Such a list
// leaves a login requested from elsewhere to the settings.
export const AgentList = observer(function AgentList(props: { offer?: string[]; onInstalling?: (id: string | null) => void }) {
    const { offer } = props;
    const catalog = appStore.agent.session?.harnesses ?? null;
    const available = catalog ? Object.values(catalog.available) : [];
    const [selected, setSelected] = React.useState<string | null>(null);
    // Agent whose install RPC is in flight; shown in the list with a preloader until it resolves.
    const [installingId, setInstallingId] = React.useState<string | null>(null);
    const [busy, setBusy] = React.useState(false);
    const [error, setError] = React.useState<string | null>(null);
    // Harness whose login terminal is shown.
    const [authId, setAuthId] = React.useState<string | null>(null);
    const authBodyRef = React.useRef<HTMLDivElement>(null);
    const [expandedId, setExpandedId] = React.useState<string | null>(null);
    // Variables to add to the expanded env editor (from an env-var auth method); `n` re-triggers.
    const [envPrefill, setEnvPrefill] = React.useState<{ id: string; vars: string[]; n: number } | null>(null);
    const [confirmRemove, setConfirmRemove] = React.useState<{ id: string; name: string } | null>(null);
    const [confirmReset, setConfirmReset] = React.useState<{ id: string; name: string } | null>(null);

    const installed = catalog ? Object.values(catalog.installed).map(h => h.info) : [];
    const pending = installingId && !catalog?.installed[installingId]
        ? available.find(a => a.id === installingId)
        : undefined;
    const listed = pending ? [...installed, pending] : installed;
    const offered = (offer ?? []).map(id => listed.find(i => i.id === id) ?? available.find(a => a.id === id))
        .filter((i): i is (typeof available)[number] => !!i);
    const items = [...offered, ...listed.filter(i => !offered.some(o => o.id === i.id))];

    const installable: SelectInputOption[] = available
        .filter(a => !catalog?.installed[a.id] && a.id !== installingId && !offer?.includes(a.id))
        .map(a => ({ value: a.id, title: a.name || a.id, hint: a.version || undefined }));

    const run = async (op: () => Promise<unknown>) => {
        setBusy(true);
        setError(null);
        try {
            await op();
        } catch (e: any) {
            setError(e?.message ?? String(e));
        } finally {
            setBusy(false);
        }
    };

    const install = (id: string | null) => run(async () => {
        if (!catalog || !id) return;
        setInstallingId(id);
        props.onInstalling?.(id);
        setSelected(null);
        try {
            await catalog.install(id);
        } finally {
            setInstallingId(null);
            props.onInstalling?.(null);
        }
    });

    const authenticate = (harness: HarnessStore, methodId?: string) => run(async () => {
        setAuthId(harness.info.id);
        // Starting again would abort the running login, maybe one another page is showing.
        if (loginRunning(harness)) return;
        try {
            let size: { width: number; height: number } | undefined;
            if (isTouchDevice()) {
                // Two frames: the dialog is on screen and can be measured. Sent only now, a later
                // resize would restart the browser and lose the login.
                await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
                if (authBodyRef.current) size = loginPictureSize(authBodyRef.current);
            }
            // Returns once the flow started; the modal follows it until the user closes it.
            try {
                await harness.authenticate(methodId ?? null, size?.width, size?.height);
            } catch (e) {
                // An older agent takes no size and rejects the call before anything starts.
                if (!size || !isUnknownAgentCall(e, "authenticate")) throw e;
                await harness.authenticate(methodId ?? null);
            }
        } catch (e) {
            setAuthId(null);
            throw e;
        }
    });

    // Login requested from elsewhere (an agent's "needs login" error); runs once the agent is listed.
    const authRequest = offer ? null : appStore.state.settingsRequest?.authHarness ?? null;
    const requested = authRequest ? catalog?.installed[authRequest] ?? null : null;
    React.useEffect(() => {
        if (!requested) return;
        appStore.state.takeAuthRequest();
        authenticate(requested);
    }, [requested]);

    const closeAuth = () => {
        const harness = authId ? catalog?.installed[authId] : null;
        setAuthId(null);
        // No-op on the agent once the flow ended; otherwise aborts it.
        harness?.close_auth().catch(e => setError(e?.message ?? String(e)));
    };
    const authHarness = authId ? catalog?.installed[authId] ?? null : null;

    const remove = () => run(async () => {
        if (!catalog || !confirmRemove) return;
        const id = confirmRemove.id;
        setConfirmRemove(null);
        await catalog.uninstall(id);
    });

    const reset = () => run(async () => {
        const harness = confirmReset ? catalog?.installed[confirmReset.id] : null;
        setConfirmReset(null);
        await harness?.reset();
    });

    return (
        <>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__ssh_keys_list">
                    {items.length === 0 ? (
                        <div className="activity_bar__ssh_keys_empty">{t("agents_settings_empty")}</div>
                    ) : items.map(info => {
                        const harness = catalog?.installed[info.id] ?? null;
                        const status = harness?.status;
                        return (
                        <div key={info.id} className="activity_bar__ssh_key_item activity_bar__agents_item">
                        <div
                            className={"activity_bar__agents_item_header" + (harness ? " activity_bar__agents_item_header--clickable" : "")}
                            onClick={() => harness && unsavedGuard.guardLeave(() => {
                                // Opened by hand: the editor must not take over an earlier method pick.
                                setEnvPrefill(null);
                                setExpandedId(id => id === info.id ? null : info.id);
                            })}
                        >
                            <div className="activity_bar__ssh_key_info">
                                <span className="activity_bar__ssh_key_name">{info.name || info.id}</span>
                                {info.description && <span className="activity_bar__agents_description">{info.description}</span>}
                                <HarnessStatus status={harness?.status ?? ""} message={harness?.status_message ?? null} modelCount={harness?.models.length ?? 0} />
                            </div>
                            <div className="activity_bar__ssh_key_actions" onClick={e => e.stopPropagation()}>
                                {info.id === installingId ? (
                                    <span className="activity_bar__agents_installing">
                                        <span className="activity_bar__agents_spinner" />
                                        {t("agents_settings_installing")}
                                    </span>
                                ) : !harness ? (
                                    <Clickable onClick={() => { if (!busy) install(info.id); }}>
                                        <button className="activity_bar__ssh_key_use" disabled={busy} title={busy ? t("agents_settings_installing") : undefined}>{t("agents_settings_install")}</button>
                                    </Clickable>
                                ) : <>
                                    {/* First: the actions are right-aligned, so its arrival moves nothing. */}
                                    {harness && status === "error" && (
                                        <Clickable onClick={() => run(() => harness.check())}>
                                            <button className="activity_bar__ssh_key_use" disabled={busy}>{t("agents_settings_retry")}</button>
                                        </Clickable>
                                    )}
                                    {harness && (
                                        <AuthButton
                                            harness={harness}
                                            disabled={busy || status === "authenticating"}
                                            onAuth={methodId => authenticate(harness, methodId)}
                                            onEnvVars={vars => {
                                                unsavedGuard.guardLeave(() => {
                                                    setExpandedId(info.id);
                                                    setEnvPrefill(p => ({ id: info.id, vars, n: (p?.n ?? 0) + 1 }));
                                                });
                                            }}
                                            onOpen={() => setAuthId(info.id)}
                                            onCancel={() => harness.close_auth().catch(e => setError(e?.message ?? String(e)))}
                                        />
                                    )}
                                    <Clickable onClick={() => setConfirmRemove({ id: info.id, name: info.name || info.id })}>
                                        <button className="activity_bar__ssh_key_remove" disabled={busy}>{t("agents_settings_remove")}</button>
                                    </Clickable>
                                </>}
                            </div>
                        </div>
                        {harness && expandedId === info.id && (
                            <>
                                <AgentEnvEditor harness={harness} prefill={envPrefill?.id === info.id ? envPrefill : null} />
                                <div className="activity_bar__agents_reset">
                                    <span className="activity_bar__agents_reset_hint">{t("agents_settings_reset_hint")}</span>
                                    <Clickable onClick={() => setConfirmReset({ id: info.id, name: info.name || info.id })}>
                                        <button className="activity_bar__agents_reset_btn" disabled={busy || harness.status === "authenticating"}>
                                            {t("agents_settings_reset")}
                                        </button>
                                    </Clickable>
                                </div>
                            </>
                        )}
                        </div>
                        );
                    })}
                </div>
            </div>

            <div className="activity_bar__ssh_form_header">{t("agents_settings_install_title")}</div>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__agents_install_row">
                    <SelectInput
                        className="activity_bar__agents_select"
                        value={selected}
                        options={installable}
                        onChange={setSelected}
                        placeholder={t("agents_settings_select_placeholder")}
                        searchable
                        searchPlaceholder={t("agent_backend_search")}
                        emptyText={t("agents_settings_none_available")}
                    />
                    <Clickable onClick={() => install(selected)}>
                        <button
                            className="activity_bar__dialog_btn activity_bar__dialog_btn--create"
                            disabled={!catalog || !selected || busy}
                        >
                            {t("agents_settings_install")}
                        </button>
                    </Clickable>
                </div>
            </div>

            {error && <div className="activity_bar__settings_section activity_bar__agents_error">{error}</div>}

            {authHarness && <AgentAuthModal harness={authHarness} onClose={closeAuth} bodyRef={authBodyRef} />}

            {confirmReset && (
                <ConfirmDialog focusStart="cancel"
                    title={t("agents_settings_reset_title")}
                    message={t("agents_settings_reset_confirm").replace("{name}", confirmReset.name)}
                    confirmLabel={t("agents_settings_reset")}
                    danger
                    onConfirm={reset}
                    onCancel={() => setConfirmReset(null)}
                />
            )}

            {confirmRemove && (
                <ConfirmDialog focusStart="cancel"
                    title={t("agents_settings_remove_title")}
                    message={t("agents_settings_remove_confirm").replace("{name}", confirmRemove.name)}
                    confirmLabel={t("agents_settings_remove")}
                    danger
                    onConfirm={remove}
                    onCancel={() => setConfirmRemove(null)}
                />
            )}
        </>
    );
});
