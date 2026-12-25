import React from "react";
import { appStore } from "@/app_store";

// One setting as the backend declares it (TeamCatalog.settings_declaration): the dialogs' rows, validation and
// restart hints are generated from this list, never from a list of their own.
export interface SettingDecl {
    key: string;
    level: "team" | "project" | "link";
    group: string;               // team: General | Talker | Doer; project: General | Budget
    name: string;
    desc: string;
    kind: "num" | "text";
    default: number | string;
    unit: string;
    min: number | null;
    max: number | null;
    member_override: boolean;
    needs_restart: boolean;
    follows?: string;            // while it has no value of its own: this setting's own value, if set
}

let cached: SettingDecl[] | null = null;
let loading: Promise<void> | null = null;

// The declaration, fetched once per page load; empty until it arrives.
export function useDeclaration(): SettingDecl[] {
    const [list, setList] = React.useState<SettingDecl[]>(cached ?? []);
    React.useEffect(() => {
        if (cached) return;
        loading ??= appStore.agent.session.teams.settings_declaration()
            .then((l: SettingDecl[]) => { cached = l; })
            .finally(() => { loading = null; });
        let live = true;
        loading!.then(() => { if (live && cached) setList(cached); });
        return () => { live = false; };
    }, []);
    return list;
}

export const declOf = (list: SettingDecl[], key: string): SettingDecl | undefined => list.find(d => d.key === key);
