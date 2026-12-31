import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Dialog } from "@/components/toolkit/Dialog";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { TextInput } from "@/components/toolkit/TextInput";
import { KB_FILE_ACCEPT, readKbFile } from "@/utils/kb_file";
import { t } from "@/i18n";
import { appStore } from "@/app_store";

// Starting knowledge besides the ids of the built-in files.
const OWN = ":own", NOTHING = ":nothing";

const errorText = (e: any) => e?.message ?? String(e);

// A new member with its starting knowledge: Team settings and the setup wizard, which each say what adding does. The first member of a team is prefilled as the lead; all of it can be changed.
export const AddMemberDialog = observer(function AddMemberDialog(props: {
    first: boolean; onAdd: (name: string, role: string, kb: string) => unknown; onClose: () => void;
}) {
    const [first] = React.useState(() => props.first);
    const [name, setName] = React.useState(() => first ? "Lead" : t("teams_new_member_name"));
    const [role, setRole] = React.useState(first ? "lead" : "");
    const [files, setFiles] = React.useState<{ id: string; name: string }[] | null>(null);
    const [chosen, setChosen] = React.useState<string | null>(null);   // null = the prefill
    const [own, setOwn] = React.useState<File | null>(null);
    const [error, setError] = React.useState<string | null>(null);
    const [busy, setBusy] = React.useState(false);
    const input = React.useRef<HTMLInputElement>(null);

    React.useEffect(() => {
        let live = true;
        appStore.agent.session.teams!.kb_files().then(
            (l: { id: string; name: string }[]) => { if (live) setFiles(l); },
            (e: any) => { if (live) { setFiles([]); setError(errorText(e)); } });
        return () => { live = false; };
    }, []);

    const prefill = first ? "lead-simple" : "member-simple";
    const source = chosen ?? (files?.some(f => f.id === prefill) ? prefill : NOTHING);
    const ready = !!files && !busy && !!name.trim() && (source !== OWN || !!own);

    const add = async () => {
        if (!ready) return;
        setBusy(true); setError(null);
        try {
            const catalog = appStore.agent.session.teams!;
            const kb = source === NOTHING ? "" : source === OWN ? await readKbFile(own!) : await catalog.kb_file(source);
            await props.onAdd(name.trim(), role.trim(), kb);
            props.onClose();
        } catch (e) {
            setError(errorText(e));
            setBusy(false);
        }
    };

    return (
        <Dialog onTop title={t("teams_add_member")} onClose={props.onClose}>
            <div className="teams_settings__field" data-testid="add-member-dialog">
                <span className="teams_settings__label">{t("teams_name")}</span>
                <TextInput className="teams_settings__input" testId="add-member-name" value={name} onChange={setName} onEnter={add} selectOnFocus />
            </div>
            <div className="teams_settings__field">
                <span className="teams_settings__label">{t("teams_role")}</span>
                <TextInput className="teams_settings__input" testId="add-member-role" placeholder={t("teams_role")} value={role} onChange={setRole} onEnter={add} />
            </div>
            <div className="teams_settings__field">
                <span className="teams_settings__label">{t("kb_starting")}</span>
                <SelectInput className="teams_settings__select_input" testId="add-member-kb" value={files ? source : null}
                    placeholder={t("kb_loading")} onChange={v => { setChosen(v); setError(null); }}
                    options={[
                        ...(files ?? []).map(f => ({ value: f.id, title: f.name })),
                        { value: OWN, title: t("kb_own_file") },
                        { value: NOTHING, title: t("kb_no_file") },
                    ]} />
            </div>
            {source === OWN && (
                <div className="teams_settings__actions teams_settings__actions--left">
                    <Clickable onClick={() => input.current?.click()}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" data-testid="add-member-choose">{t("kb_choose_file")}</button>
                    </Clickable>
                    {own && <span className="teams_settings__hint">{own.name}</span>}
                    <input ref={input} type="file" accept={KB_FILE_ACCEPT} hidden data-testid="add-member-file" onChange={e => {
                        const file = e.target.files?.[0];
                        if (file) { setOwn(file); setError(null); }
                        e.target.value = "";
                    }} />
                </div>
            )}
            {!error && <div className="teams_settings__hint">{t("kb_starting_hint")}</div>}
            {error && (
                <>
                    <div className="teams_settings__error" data-testid="add-member-error">{error}</div>
                    <div className="teams_settings__hint">{t("kb_not_added")}</div>
                </>
            )}
            <div className="activity_bar__dialog_actions">
                <Clickable onClick={props.onClose}><button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" data-dialog-button="cancel">{t("settings_cancel")}</button></Clickable>
                <Clickable onClick={add}>
                    <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={!ready} data-testid="add-member-save" data-dialog-button="main">{t("teams_add_member")}</button>
                </Clickable>
            </div>
        </Dialog>
    );
});
