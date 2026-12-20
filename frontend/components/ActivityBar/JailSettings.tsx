import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { Clickable } from "@/components/toolkit/Clickable";
import type { JailEngineInfoStore } from "@/app_store/agent/JailEngineInfo.generated";
import { t, TranslationKey } from "@/i18n";

// Sandbox (jail engine) settings: the one engine that isolates agents, logins and browsers.
// Backend: agent.app.jail_settings.JailSettings.

const ORDER = ["fence", "nsjail", "auto", "none"];

function Capabilities(props: { info: JailEngineInfoStore }) {
    const i = props.info;
    if (!i.isolated) {
        return <div className="activity_bar__jail_caps"><span className="activity_bar__jail_cap activity_bar__jail_cap--warn">{t("jail_cap_unjailed")}</span></div>;
    }
    const caps: [boolean, TranslationKey][] = [
        [i.fs_model === "allowlist", "jail_cap_fs_allowlist"],
        [i.pid_isolation, "jail_cap_pid"],
        [i.private_range_block, "jail_cap_private"],
        [i.domain_allowlist, "jail_cap_domains"],
        [i.port_access, "jail_cap_ports"],
        [i.per_path_sockets, "jail_cap_sockets"],
    ];
    return (
        <div className="activity_bar__jail_caps">
            {caps.map(([on, key]) => (
                <span key={key} className={"activity_bar__jail_cap" + (on ? " activity_bar__jail_cap--on" : "")}>
                    {on ? "✓ " : "✗ "}{t(key)}
                </span>
            ))}
            {i.enter !== "none" && (
                <span className="activity_bar__jail_cap activity_bar__jail_cap--on">
                    ✓ {t(i.enter === "sibling" ? "jail_cap_enter_sibling" : "jail_cap_enter_same")}
                </span>
            )}
        </div>
    );
}

function EngineOption(props: {
    id: string;
    title: string;
    info: JailEngineInfoStore | null;
    selected: boolean;
    onSelect: () => void;
}) {
    const { info } = props;
    const unavailable = info !== null && !info.available;
    return (
        <Clickable onClick={props.onSelect}>
            <button className={"activity_bar__jail_option" + (props.selected ? " active" : "") + (unavailable ? " activity_bar__jail_option--unavailable" : "")}>
                <div className="activity_bar__jail_option_head">
                    <span className="activity_bar__jail_option_name">{props.title}</span>
                    {info && (
                        <span className={"activity_bar__agents_status activity_bar__agents_status--" + (info.available ? "ready" : "error")}>
                            {info.available ? t("jail_available") : t("jail_unavailable")}
                        </span>
                    )}
                    {props.selected && <span className="activity_bar__theme_check">✓</span>}
                </div>
                {info && !info.available && <div className="activity_bar__jail_reason">{info.reason}</div>}
                {info && <Capabilities info={info} />}
                {!info && <div className="activity_bar__jail_reason">{t(props.id === "auto" ? "jail_auto_desc" : "jail_default_desc")}</div>}
            </button>
        </Clickable>
    );
}

export const JailSettings = observer(function JailSettings() {
    const jail = appStore.agent.session?.jail ?? null;
    const [engine, setEngine] = React.useState<string | null>(null);
    const [busy, setBusy] = React.useState(false);
    const [error, setError] = React.useState<string | null>(null);

    React.useEffect(() => {
        jail?.refresh().catch(() => {});
    }, [jail]);

    if (!jail) return <div className="activity_bar__settings_section">{t("jail_not_connected")}</div>;

    const chosen = engine ?? jail.engine;
    const dirty = chosen !== jail.engine;
    const engines = ORDER.filter(id => id === "auto" || jail.engines[id]);

    const apply = async () => {
        setBusy(true);
        setError(null);
        try {
            await jail.set_engine(chosen);
            setEngine(null);
        } catch (e: any) {
            setError(e?.message ?? String(e));
        } finally {
            setBusy(false);
        }
    };

    return (
        <>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__settings_section_title">{t("jail_title")}</div>
                <div className="activity_bar__jail_effective">
                    {t("jail_in_effect")}: <b>{jail.effective_engine}</b>
                    {jail.error && <div className="activity_bar__jail_reason activity_bar__jail_reason--error">{jail.error}</div>}
                </div>
                <div className="activity_bar__jail_list">
                    <EngineOption id="" title={`${t("jail_default")} (${jail.default_engine})`} info={null}
                                  selected={chosen === ""} onSelect={() => setEngine("")} />
                    {engines.map(id => (
                        <EngineOption key={id} id={id} title={id} info={id === "auto" ? null : jail.engines[id] ?? null}
                                      selected={chosen === id} onSelect={() => setEngine(id)} />
                    ))}
                </div>
            </div>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__jail_note">{t("jail_applies_note")}</div>
                {error && <div className="activity_bar__jail_reason activity_bar__jail_reason--error">{error}</div>}
                <div className="activity_bar__jail_actions">
                    <Clickable onClick={() => { jail.refresh().catch(() => {}); }}>
                        <button className="activity_bar__dialog_btn">{t("jail_recheck")}</button>
                    </Clickable>
                    <Clickable onClick={() => { if (dirty && !busy) apply(); }}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!dirty || busy}>
                            {busy ? t("jail_applying") : t("jail_apply")}
                        </button>
                    </Clickable>
                </div>
            </div>
        </>
    );
});
