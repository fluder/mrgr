import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { t } from "@/i18n";
import { PRESETS, SetupWizardStore } from "./store";

const TITLES = { small: "wizard_set_small", product: "wizard_set_product", full: "wizard_set_full" } as const;

export const TeamStep = observer(function TeamStep(props: { store: SetupWizardStore }) {
    const { store } = props;
    const own = store.ownTeam;
    // The rows of the team list in Settings > Teams; the chosen one is outlined.
    const row = (id: "own" | keyof typeof PRESETS, title: string, detail: string, disabled?: boolean) => (
        <Clickable onClick={() => { if (!disabled) store.choose(id); }}>
            <button className={`teams_settings__row setup_wizard__row${store.choice === id ? " setup_wizard__row--chosen" : ""}`}
                    data-testid={`wizard-team-${id}`} aria-pressed={store.choice === id} disabled={disabled}>
                <span className="teams_settings__row_title">{title}</span>
                <span className="teams_settings__row_detail">{detail}</span>
            </button>
        </Clickable>
    );
    return (
        <>
            <div className="activity_bar__dialog_title">{t("wizard_team_title")}</div>
            <div className="setup_wizard__own">
                {row("own", t("wizard_set_own"),
                    !store.teams.length ? t("wizard_no_own_teams") : own ? own.members.map(m => m.name).join(", ") || t("teams_no_members") : t("wizard_own_hint"),
                    !store.teams.length)}
                <SelectInput className="teams_settings__select_input setup_wizard__own_select" testId="wizard-own-select" value={own?.id ?? null}
                    placeholder={t("wizard_choose_team")} isDisabled={!store.teams.length || store.starting}
                    options={store.teams.map(x => ({ value: x.id, title: x.name }))} onChange={v => store.chooseOwn(v)} />
            </div>
            {/* Of the three ready sets below, not of an own team. */}
            <div className="teams_settings__hint" data-testid="wizard-change-later">{t("wizard_change_later")}</div>
            {(Object.keys(PRESETS) as (keyof typeof PRESETS)[]).map(set => (
                <React.Fragment key={set}>{row(set, t(TITLES[set]), PRESETS[set].join(", "))}</React.Fragment>
            ))}
        </>
    );
});
