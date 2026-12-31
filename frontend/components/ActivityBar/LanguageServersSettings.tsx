import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { SelectInput, SelectInputOption } from "@/components/toolkit/SelectInput";
import { appStore } from "@/app_store";
import type { LanguageServerStore } from "@/app_store/agent/LanguageServer.generated";
import type { LanguageServerInfoStore } from "@/app_store/agent/LanguageServerInfo.generated";
import { TextInput } from "@/components/toolkit/TextInput";
import { t } from "@/i18n";
import { Icon } from "@/components/toolkit/Icon";

function formatBytes(n: number): string {
    if (n < 1024) return `${n} B`;
    const units = ["KB", "MB", "GB", "TB"];
    let v = n / 1024;
    let i = 0;
    while (v >= 1024 && i < units.length - 1) { v /= 1024; i++; }
    return `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`;
}

// Diagnostic codes of one server that the editor hides: chips with a remove button and a field to add a code.
const IgnoredCodes = observer(function IgnoredCodes(props: { server: LanguageServerStore; onChange: (codes: number[]) => void }) {
    const [value, setValue] = React.useState("");
    const codes = [...props.server.ignored_codes];
    // Why a typed code can't be added (shown under the field, Add disabled); null when it can or the field is empty.
    const problem = (typed: string): string | null => {
        if (!typed.trim()) return null;
        const n = Number(typed.trim());
        if (!Number.isInteger(n) || n <= 0) return t("lsp_ignored_invalid");
        if (codes.includes(n)) return t("lsp_ignored_duplicate");
        return null;
    };
    const error = problem(value);
    const add = (typed: string = value) => {
        if (!typed.trim() || problem(typed)) return;
        setValue("");
        props.onChange([...codes, Number(typed.trim())]);
    };
    return (
        <div className="activity_bar__lsp_ignored">
            <span className="activity_bar__lsp_ignored_hint">{t("lsp_ignored_title")}. {t("lsp_ignored_hint")}</span>
            <div className="activity_bar__lsp_ignored_chips">
                {codes.map(c => (
                    <span key={c} className="activity_bar__lsp_ignored_chip">
                        {c}
                        <Clickable onClick={() => props.onChange(codes.filter(x => x !== c))}><button aria-label="Remove"><Icon name="x" line /></button></Clickable>
                    </span>
                ))}
            </div>
            <div className="activity_bar__lsp_ignored_add">
                <TextInput value={value} onChange={setValue} onEnter={v => add(v)} placeholder={t("lsp_ignored_placeholder")} />
                <Clickable onClick={() => add()}>
                    <button className="activity_bar__ssh_key_use" disabled={!value.trim() || !!error}>{t("lsp_ignored_add")}</button>
                </Clickable>
            </div>
            {error && <div className="activity_bar__agents_error">{error}</div>}
        </div>
    );
});

export const LanguageServersSettings = observer(function LanguageServersSettings() {
    const catalog = appStore.agent.session?.language_servers ?? null;
    const [selected, setSelected] = React.useState<string | null>(null);
    // Servers whose install/uninstall RPC is in flight.
    const [busyIds, setBusyIds] = React.useState<Set<string>>(new Set());
    const [expandedId, setExpandedId] = React.useState<string | null>(null);
    const [error, setError] = React.useState<string | null>(null);

    const available = catalog ? Object.values(catalog.available) : [];
    // Installed (incl. installing/failed) servers; those missing from the registry are still listed.
    const items: LanguageServerInfoStore[] = catalog
        ? Object.values(catalog.installed).map(s => s.info).sort((a, b) => a.name.localeCompare(b.name))
        : [];
    const addable: SelectInputOption[] = available
        .filter(a => !catalog?.installed[a.id])
        .sort((a, b) => Number(b.installable) - Number(a.installable) || a.name.localeCompare(b.name))
        .map(a => ({
            value: a.id,
            title: a.name || a.id,
            hint: a.installable
                ? [a.languages.join(", "), a.version].filter(Boolean).join(" · ")
                : `${t("lsp_settings_not_installable")}${a.unsupported_reason ? `: ${a.unsupported_reason}` : ""}`,
            isDisabled: !a.installable,
        }));

    const run = async (id: string, op: () => Promise<unknown>) => {
        setBusyIds(s => new Set(s).add(id));
        setError(null);
        try {
            await op();
        } catch (e: any) {
            setError(e?.message ?? String(e));
        } finally {
            setBusyIds(s => { const n = new Set(s); n.delete(id); return n; });
        }
    };

    return (
        <>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__ssh_keys_list">
                    {items.length === 0 ? (
                        <div className="activity_bar__ssh_keys_empty">{t(catalog ? "lsp_settings_empty" : "lsp_settings_unavailable")}</div>
                    ) : items.map(info => {
                        const server = catalog?.installed[info.id] ?? null;
                        const status = server?.status;
                        const busy = busyIds.has(info.id);
                        const hasLog = !!server && (server.status === "failed" || !!server.log);
                        return (
                            <div key={info.id} className="activity_bar__ssh_key_item activity_bar__agents_item">
                                <div className="activity_bar__agents_item_header">
                                    <div className="activity_bar__ssh_key_info">
                                        <span className="activity_bar__ssh_key_name">
                                            {info.name || info.id}
                                            {(server?.installed_version || info.version) && (
                                                <span className="activity_bar__lsp_version">{server?.installed_version ?? info.version}</span>
                                            )}
                                        </span>
                                        {info.description && <span className="activity_bar__agents_description" title={info.description}>{info.description}</span>}
                                        <span className="activity_bar__lsp_meta">
                                            {[info.languages.join(", "), info.source].filter(Boolean).join(" · ")}
                                        </span>
                                        {status === "installing" && (
                                            <span className="activity_bar__agents_status">
                                                <span className="activity_bar__agents_spinner" />
                                                {t("lsp_settings_installing")}
                                            </span>
                                        )}
                                        {status === "installed" && (
                                            <span className="activity_bar__agents_status activity_bar__agents_status--ready">{t("lsp_settings_installed")}</span>
                                        )}
                                        {status === "failed" && (
                                            <span className="activity_bar__agents_status activity_bar__agents_status--error" title={server?.error ?? undefined}>
                                                {t("lsp_settings_failed")}{server?.error ? `: ${server.error}` : ""}
                                            </span>
                                        )}
                                    </div>
                                    <div className="activity_bar__ssh_key_actions">
                                        {hasLog && (
                                            <Clickable onClick={() => setExpandedId(id => id === info.id ? null : info.id)}>
                                                <button className="activity_bar__ssh_key_use">
                                                    {t(expandedId === info.id ? "lsp_settings_hide_log" : "lsp_settings_show_log")}
                                                </button>
                                            </Clickable>
                                        )}
                                        {status === "failed" && (
                                            <Clickable onClick={() => run(info.id, () => catalog!.install(info.id))}>
                                                <button className="activity_bar__ssh_key_use" disabled={busy || !info.installable}>
                                                    {t("lsp_settings_retry")}
                                                </button>
                                            </Clickable>
                                        )}
                                        <Clickable onClick={() => run(info.id, () => catalog!.uninstall(info.id))}>
                                            <button className="activity_bar__ssh_key_remove" disabled={busy}>
                                                {t(status === "installing" ? "lsp_settings_cancel" : "lsp_settings_remove")}
                                            </button>
                                        </Clickable>
                                    </div>
                                </div>
                                {server?.status === "installed" && (
                                    <IgnoredCodes server={server} onChange={codes => run(info.id, () => catalog!.set_ignored_codes(info.id, codes))} />
                                )}
                                {hasLog && expandedId === info.id && (
                                    <pre className="activity_bar__lsp_log">{server!.log || t("lsp_settings_no_log")}</pre>
                                )}
                            </div>
                        );
                    })}
                </div>
            </div>

            <div className="activity_bar__ssh_form_header">{t("lsp_settings_install_title")}</div>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__agents_install_row">
                    <SelectInput
                        className="activity_bar__agents_select"
                        value={selected}
                        options={addable}
                        onChange={setSelected}
                        placeholder={t("lsp_settings_select_placeholder")}
                        searchable
                        searchPlaceholder={t("lsp_settings_search")}
                        emptyText={t("lsp_settings_none_available")}
                    />
                    <Clickable onClick={() => {
                        if (!catalog || !selected) return;
                        const id = selected;
                        setSelected(null);
                        run(id, () => catalog.install(id));
                    }}>
                        <button
                            className="activity_bar__dialog_btn activity_bar__dialog_btn--create"
                            disabled={!catalog || !selected || (selected ? busyIds.has(selected) : false)}
                        >
                            {t("lsp_settings_install")}
                        </button>
                    </Clickable>
                </div>
                {catalog && (
                    <span className="activity_bar__lsp_cache">
                        {t("lsp_settings_cache")
                            .replace("{used}", formatBytes(catalog.cache_bytes))
                            .replace("{limit}", formatBytes(catalog.cache_limit_bytes))}
                    </span>
                )}
            </div>

            {error && <div className="activity_bar__settings_section activity_bar__agents_error">{error}</div>}
        </>
    );
});
