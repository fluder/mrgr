import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { t } from "@/i18n";
import "./s.overlay_select.css";

/**
 * Picks the version of a file shown in the editor: the branch or one of the overlays (deliveries)
 * that change it. Rendered in the floating group over the editor (after the
 * preview / save buttons), right aligned. Its width is its longest option name, up to a maximum.
 * Nothing is shown when the file has no overlays.
 */
export const OverlaySelect = observer((props: { path: string | null }) => {
    const overlay = appStore.overlay;
    const container = appStore.agent.session.container as any;
    const branch: string = container?.workspace?.name ?? t("review_no_branch");
    const options = overlay.optionsFor(props.path, branch)
        .map(o => o.withdrawn ? { ...o, label: t("overlay_withdrawn_option").replace("{name}", o.label) } : o);
    if (!options.length) return null;
    const onChange = (key: string | null) => {
        const o = options.find(x => x.key === (key ?? ""));
        if (!o) return;
        if (o.overlay) overlay.set(o.overlay.sessionId, o.overlay.changeId);
        else overlay.reset();
    };
    return (
        <div className="overlay_select">
            <div className="overlay_select__sizer" aria-hidden="true">
                {options.map(o => <div key={o.key} className="overlay_select__sizer_item">{o.label}</div>)}
            </div>
            <SelectInput
                className="overlay_select__input"
                value={overlay.optionKey()}
                options={options.map(o => ({ value: o.key, title: o.label }))}
                onChange={onChange}
                tooltip={t("overlay_select_tooltip")}
                testId="overlay-select"
            />
        </div>
    );
});
