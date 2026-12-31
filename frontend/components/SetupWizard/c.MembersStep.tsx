import React from "react";
import { observer } from "mobx-react-lite";
import { TextInput } from "@/components/toolkit/TextInput";
import { AddMemberDialog } from "@/components/TeamSettings/c.AddMemberDialog";
import { MemberRows } from "@/components/TeamSettings/c.MemberRows";
import { t } from "@/i18n";
import { SetupWizardStore } from "./store";

export const MembersStep = observer(function MembersStep(props: { store: SetupWizardStore }) {
    const { store } = props;
    const [adding, setAdding] = React.useState(false);
    const rows = store.members.map((m, i) => ({
        id: String(m.key), name: m.name, role: m.role,
        onChange: (patch: { name?: string; role?: string }) => store.setMember(m.key, patch),
        onDuplicate: () => store.duplicateMember(m.key),
        // The first member is the lead and stays.
        onRemove: i > 0 ? () => store.removeMember(m.key) : undefined,
    }));
    return (
        <>
            <div className="activity_bar__dialog_title">{t("wizard_members_title")}</div>
            <label className="teams_settings__field">
                {/* The error stands in the label's line: showing it moves nothing. */}
                <span className="setup_wizard__name_line">
                    <span className="teams_settings__label">{t("teams_name")}</span>
                    <span className="teams_settings__error setup_wizard__name_error" data-testid="wizard-name-error" title={store.nameError ?? undefined}>{store.nameError}</span>
                </span>
                <TextInput className={`teams_settings__input${store.nameError ? " setup_wizard__input--error" : ""}`} testId="wizard-team-name"
                    value={store.teamName} onChange={v => store.setTeamName(v)} disabled={store.starting} />
            </label>
            <MemberRows rows={rows} onAdd={() => setAdding(true)} disabled={store.starting} disabledTitle={t("wizard_starting")} />
            {/* The new member is a row of the draft: made with the others at Start team. */}
            {adding && <AddMemberDialog first={!rows.length} onClose={() => setAdding(false)}
                onAdd={(name, role, kb) => store.addMember(name, role, kb)} />}
        </>
    );
});
