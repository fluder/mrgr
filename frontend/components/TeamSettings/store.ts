import { appStore } from "@/app_store";
import type { TeamStore } from "@/app_store/agent/Team.generated";
import type { TeamMemberStore } from "@/app_store/agent/TeamMember.generated";
import { initComponentStore } from "@/utils/mobx";
import { t } from "@/i18n";
import type { SettingDecl } from "./declaration";

export type TeamTab = "general" | "models" | "sessions";
export type MemberField = "name" | "role" | "backend" | "model" | "effort" | "doer_model" | "doer_effort";
export type ApplyMode = "next" | "now";
export const ALL = "";   // the Sessions scope of the team values; otherwise a member id (its overrides)

// Draft of the Team settings dialog: names, member fields and setting values are edited locally and saved together
// (Save); add / duplicate / remove of members act at once (they are asked for in the row).
export class TeamSettingsStore {
    teamId: string;
    tab: TeamTab = "general";
    nameEdit: string | null = null;
    edits = new Map<string, Partial<Record<MemberField, string>>>();
    // Drafts of setting values: "<scope>|<key>" -> value; null = back to the default (team) / remove the override (member).
    drafts = new Map<string, number | null>();
    scope: string = ALL;
    apply: ApplyMode = "next";
    restartCount = 0;
    rowErrors = new Map<string, string>();
    asked: string | null = null;      // member id whose remove question is shown
    error: string | null = null;
    busy = false;
    decl: SettingDecl[] = [];

    constructor(teamId: string) {
        this.teamId = teamId;
        initComponentStore(this);
    }

    get catalog() { return appStore.agent.session?.teams ?? null; }
    get team(): TeamStore | null { return this.catalog?.teams.find(x => x.id === this.teamId) ?? null; }
    get teamDecl(): SettingDecl[] { return this.decl.filter(d => d.level === "team"); }

    // The team's value for a key: its own (draft, else stored), else what it falls back to.
    teamValue(d: SettingDecl): number {
        return this.ownTeamValue(d) ?? this.fallbackValue(d, ALL);
    }
    ownTeamValue(d: SettingDecl): number | undefined {
        const draft = this.drafts.get(this.draftKey(ALL, d.key));
        if (draft !== undefined) return draft ?? undefined;
        return this.storedTeam(d.key);
    }
    // What a row shows in `scope` without a value of its own there (as TeamCatalog.setting_value resolves it):
    // member scope: the team's own value; then the own value of the setting it follows; then the default.
    fallbackValue(d: SettingDecl, scope: string = this.scope): number {
        const own = scope === ALL ? undefined : this.ownTeamValue(d);
        if (own !== undefined) return own;
        const followed = d.follows ? this.teamDecl.find(x => x.key === d.follows) : undefined;
        if (!followed) return this.defaultOf(d);
        const mine = scope === ALL ? undefined : this.overrideValue(scope, followed);
        const team = this.ownTeamValue(followed);
        // a team value equal to the default is not stored, so it is not followed
        return mine ?? (team !== undefined && team !== this.defaultOf(followed) ? team : this.defaultOf(d));
    }
    get name(): string { return this.nameEdit ?? this.team?.name ?? ""; }
    get harnesses() { return appStore.agent.session?.harnesses?.installed ?? {}; }
    setDecl(list: SettingDecl[]) { this.decl = list; }
    setMember(m: TeamMemberStore, patch: Partial<Record<MemberField, string>>) {
        const edit = { ...(this.edits.get(m.id) ?? {}), ...patch };
        // an edit equal to the saved value is no edit
        for (const k of Object.keys(edit) as MemberField[]) if (edit[k] === (m[k] ?? "")) delete edit[k];
        if (Object.keys(edit).length) this.edits.set(m.id, edit); else this.edits.delete(m.id);
        this.refreshRestart();
    }
    setBackend(m: TeamMemberStore, backend: string) { this.setMember(m, { backend, model: "", effort: "", doer_model: "", doer_effort: "" }); }
    // null = no number in the field: the edit of this key is dropped.
    setValue(d: SettingDecl, v: number | null) {
        this.rowErrors.delete(this.draftKey(this.scope, d.key));
        this.error = null;
        // A setting that follows another has no own value until one is typed, also one equal to the default.
        const saved = this.scope === ALL ? this.storedTeam(d.key) ?? (d.follows ? undefined : this.defaultOf(d)) : this.storedOverride(this.scope, d.key);
        const k = this.draftKey(this.scope, d.key);
        if (v === null || v === saved) this.drafts.delete(k); else this.drafts.set(k, v);
        this.refreshRestart();
    }
    setScope(scope: string) { this.scope = scope; }
    setApply(mode: ApplyMode) { this.apply = mode; this.refreshRestart(); }
    setTab(tab: TeamTab) { this.tab = tab; }
    setName(v: string) { this.nameEdit = v; }

    // -- members / models --
    // members whose talker side changed (a restart applies it); doer fields are picked up at the next doer session
    get modelEditCount(): number {
        let n = 0;
        for (const e of this.edits.values()) if (e.backend !== undefined || e.model !== undefined || e.effort !== undefined) n++;
        return n;
    }
    get doerEditCount(): number {
        let n = 0;
        for (const e of this.edits.values()) if (e.doer_model !== undefined || e.doer_effort !== undefined) n++;
        return n;
    }
    memberValue(m: TeamMemberStore, field: MemberField): string {
        return this.edits.get(m.id)?.[field] ?? (m[field] ?? "");
    }
    // The member's own value, or undefined when it has no override.
    overrideValue(member: string, d: SettingDecl): number | undefined {
        const draft = this.drafts.get(this.draftKey(member, d.key));
        if (draft !== undefined) return draft ?? undefined;
        return this.storedOverride(member, d.key);
    }
    overrideCount(member: string): number {
        return this.teamDecl.filter(d => d.member_override && this.overrideValue(member, d) !== undefined).length;
    }
    // The value the Sessions tab shows in the current scope.
    shownValue(d: SettingDecl): number {
        return this.scope === ALL ? this.teamValue(d) : this.overrideValue(this.scope, d) ?? this.fallbackValue(d);
    }
    // Team scope: differs from the default. Member scope: has an override.
    isMarked(d: SettingDecl): boolean {
        if (this.scope !== ALL) return this.overrideValue(this.scope, d) !== undefined;
        return d.follows ? this.ownTeamValue(d) !== undefined : this.teamValue(d) !== this.defaultOf(d);
    }
    // A draft not yet saved.
    isDraft(d: SettingDecl): boolean { return this.drafts.has(this.draftKey(this.scope, d.key)); }
    resetValue(d: SettingDecl) {
        this.rowErrors.delete(this.draftKey(this.scope, d.key));
        this.error = null;
        const saved = this.scope === ALL ? this.storedTeam(d.key) : this.storedOverride(this.scope, d.key);
        const k = this.draftKey(this.scope, d.key);
        if (saved === undefined) this.drafts.delete(k); else this.drafts.set(k, null);
        this.refreshRestart();
    }
    rowError(d: SettingDecl): string | undefined { return this.rowErrors.get(this.draftKey(this.scope, d.key)); }

    // -- footer --
    get changedCount(): number {
        return this.drafts.size + this.modelEditCount + this.doerEditCount;
    }
    // Models or Sessions changed (not General): the footer's apply choice shows.
    get applyChoiceShown(): boolean { return this.changedCount > 0; }
    // What a restart would have to cover: keys read at session start, any model change, and whose.
    get restartScope(): { keys: string[]; models: boolean; members: string[] | null } {
        const needs = new Set(this.decl.filter(d => d.needs_restart).map(d => d.key));
        const changed = this.draftEntries.filter(e => needs.has(e.key));
        const models = this.modelEditCount > 0;
        const wholeTeam = changed.some(e => e.scope === ALL);
        const members = wholeTeam ? null
            : [...new Set([...changed.map(e => e.scope), ...[...this.edits.entries()].filter(([, e]) => e.backend !== undefined || e.model !== undefined || e.effort !== undefined).map(([id]) => id)])];
        return { keys: [...new Set(changed.map(e => e.key))], models, members };
    }
    get needsRestart(): boolean { const s = this.restartScope; return s.keys.length > 0 || s.models; }
    async refreshRestart() {
        if (this.apply !== "now" || !this.needsRestart) { this.restartCount = 0; return; }
        const s = this.restartScope;
        try { this.restartCount = await this.catalog!.running_sessions(this.teamId, s.keys, s.models, s.members); }
        catch { this.restartCount = 0; }
    }

    get dirty(): boolean {
        return (this.nameEdit !== null && this.nameEdit.trim() !== this.team?.name) || this.edits.size > 0 || this.drafts.size > 0;
    }
    ask(id: string | null) { this.asked = id; }

    async run(fn: () => Promise<any>): Promise<boolean> {
        this.error = null; this.busy = true;
        try { await fn(); return true; }
        catch (e: any) { this.error = e?.message ?? String(e); return false; }
        finally { this.busy = false; }
    }
    duplicateMember(id: string) { return this.run(() => this.catalog!.copy_member(this.teamId, id)); }
    removeMember(id: string) {
        this.asked = null;
        return this.run(async () => { await this.catalog!.remove_member(this.teamId, id); this.edits.delete(id); });
    }
    async save(): Promise<boolean> {
        const team = this.team;
        if (!team) return false;
        const scope = this.restartScope;
        const apply = this.apply;
        const ok = await this.run(async () => {
            const cat = this.catalog!;
            if (this.nameEdit !== null && this.nameEdit.trim() !== team.name) await cat.update_team(team.id, this.nameEdit);
            for (const m of team.members) {
                const e = this.edits.get(m.id);
                if (!e) continue;
                const backend = e.backend ?? m.backend ?? "";
                await cat.update_member(team.id, m.id, e.name ?? m.name, e.role ?? m.role, m.persona,
                    backend || null, (e.model ?? m.model) || null, (e.effort ?? m.effort) || null,
                    e.doer_model ?? m.doer_model ?? "", e.doer_effort ?? m.doer_effort ?? "");
            }
            for (const [k, v] of [...this.drafts]) {
                const i = k.indexOf("|");
                try { await cat.set_setting(team.id, k.slice(i + 1), v, k.slice(0, i) || null); }
                catch (e: any) { this.rowErrors.set(k, e?.message ?? String(e)); throw new Error(t("ts_row_errors")); }
                this.drafts.delete(k);
            }
            this.nameEdit = null; this.edits.clear();
            if (apply === "now" && (scope.keys.length || scope.models)) await cat.apply_changes(team.id, "now", scope.keys, scope.models, scope.members);
        });
        return ok;
    }

    // -- setting values --
    private draftKey = (scope: string, key: string) => `${scope}|${key}`;
    private get draftEntries() {
        return [...this.drafts.keys()].map(k => { const i = k.indexOf("|"); return { scope: k.slice(0, i), key: k.slice(i + 1) }; });
    }
    private storedTeam(key: string): number | undefined { return this.team?.settings[key] as number | undefined; }
    private storedOverride(member: string, key: string): number | undefined { return this.team?.member_overrides[member]?.[key] as number | undefined; }
    private defaultOf(d: SettingDecl): number { return d.default as number; }
}
