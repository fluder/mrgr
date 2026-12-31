import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { JailSettingsUiStore } from "./jailStore";
import type { JailEngineInfoStore } from "@/app_store/agent/JailEngineInfo.generated";
import { t, TranslationKey } from "@/i18n";
import { Icon } from "@/components/toolkit/Icon";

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
                    <Icon name={on ? "check" : "x"} /> {t(key)}
                </span>
            ))}
            {i.enter !== "none" && (
                <span className="activity_bar__jail_cap activity_bar__jail_cap--on">
                    <Icon name="check" /> {t(i.enter === "sibling" ? "jail_cap_enter_sibling" : "jail_cap_enter_same")}
                </span>
            )}
        </div>
    );
}

function EngineOption(props: {
    id: string;
    title: string;
    info: JailEngineInfoStore | null;   // null: "Container default" and "auto" (no capabilities of their own)
    reason: string;                     // why it can't run here ("" = it can)
    selected: boolean;
    saved: boolean;
    onSelect: () => void;
}) {
    const { info, reason } = props;
    // The saved choice stays clickable, so another pick can be taken back.
    const disabled = !!reason && !props.saved;
    return (
        <Clickable onClick={props.onSelect}>
            <button
                className={"activity_bar__jail_option" + (props.selected ? " active" : "") + (reason ? " activity_bar__jail_option--unavailable" : "")}
                disabled={disabled}
                data-engine={props.id || "default"}
            >
                <div className="activity_bar__jail_option_head">
                    <span className="activity_bar__jail_option_name">{props.title}</span>
                    {(info || reason) && (
                        <span className={"activity_bar__agents_status activity_bar__agents_status--" + (reason ? "error" : "ready")}>
                            {reason ? t("jail_unavailable") : t("jail_available")}
                        </span>
                    )}
                    {props.selected && <span className="activity_bar__theme_check"><Icon name="check" line /></span>}
                </div>
                {!info && <div className="activity_bar__jail_reason">{t(props.id === "auto" ? "jail_auto_desc" : "jail_default_desc")}</div>}
                {/* "Container default" leaves it to the card of that engine. */}
                {reason && props.id && <div className="activity_bar__jail_reason activity_bar__jail_reason--unavailable">{reason}</div>}
                {info && <Capabilities info={info} />}
            </button>
        </Clickable>
    );
}

export const JailSettings = observer(function JailSettings() {
    const [store] = React.useState(() => new JailSettingsUiStore());
    const jail = store.jail;

    React.useEffect(() => {
        store.recheck();
    }, [store, jail]);

    if (!jail) return <div className="activity_bar__settings_section">{t("jail_not_connected")}</div>;

    const engines = ORDER.filter(id => id === "auto" || jail.engines[id]);
    const option = (id: string, title: string, info: JailEngineInfoStore | null) => (
        <EngineOption key={id} id={id} title={title} info={info} reason={store.reason(id)}
                      selected={store.chosen === id} saved={jail.engine === id} onSelect={() => store.pick(id)} />
    );

    return (
        <>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__settings_section_title">{t("jail_title")}</div>
                <div className="activity_bar__jail_effective">
                    {t("jail_in_effect")}: <b>{jail.effective_engine}</b>
                    {jail.error && <div className="activity_bar__jail_reason activity_bar__jail_reason--error">{jail.error}</div>}
                </div>
                <div className="activity_bar__jail_list">
                    {option("", `${t("jail_default")} (${jail.default_engine})`, null)}
                    {engines.map(id => option(id, id, id === "auto" ? null : jail.engines[id] ?? null))}
                </div>
            </div>
            <div className="activity_bar__settings_section">
                <div className="activity_bar__jail_note">{t("jail_applies_note")}</div>
                {store.applyError && <div className="activity_bar__jail_reason activity_bar__jail_reason--error">{store.applyError}</div>}
                <div className="activity_bar__jail_actions">
                    <Clickable onClick={() => store.recheck()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" disabled={store.checking}>{t("jail_recheck")}</button>
                    </Clickable>
                    <Clickable onClick={() => store.apply()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!store.canApply}>
                            {store.busy ? t("jail_applying") : t("jail_apply")}
                        </button>
                    </Clickable>
                </div>
            </div>
        </>
    );
});
