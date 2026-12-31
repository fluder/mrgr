import { makeAutoObservable, runInAction, when } from "mobx";
import { appStore } from "@/app_store";
import { isUnknownAgentCall } from "@/app_store/rpc_error";
import { ManagedRepositorySessionStore } from "@/app_store/agent";
import { t } from "@/i18n";

export type TeamChoice = "own" | "small" | "product" | "full";
export type Step = "agent" | "team" | "members" | "model";
// "": as the team (a member), or the agent's default model (the team).
export type ModelPick = { backend: string; model: string };
// The agents that have a row in the wizard before they are installed; the others are in the Install agent select.
export const OFFERED_AGENTS = ["acp-claude-acp", "acp-codex-acp", "acp-gemini"];  // harness ids: "acp-" + registry id
// `kb`: the starting knowledge chosen in the Add member dialog; without it the one the dialog proposes.
export type MemberDraft = { key: number; name: string; role: string; kb?: string };

type Preset = Exclude<TeamChoice, "own">;

const ROLES = {
    Lead: "wizard_role_lead",
    Developer: "wizard_role_developer",
    Frontend: "wizard_role_frontend",
    Backend: "wizard_role_backend",
    QA: "wizard_role_qa",
    Devops: "wizard_role_devops",
} as const;

export const PRESETS: Record<Preset, (keyof typeof ROLES)[]> = {
    small: ["Lead", "Developer"],
    product: ["Lead", "Frontend", "Backend", "QA"],
    full: ["Lead", "Frontend", "Backend", "QA", "Devops"],
};

let nextKey = 1;

// The flow and choices of the setup wizard of one project. Kept while the page lives, so a skipped wizard
// comes back as it was left, and a failed start goes on where it stopped.
export class SetupWizardStore {
    step: Step = "agent";
    // The agent whose install the agent step waits for.
    installing: string | null = null;
    choice: TeamChoice = "small";
    ownTeamId: string | null = null;
    // null: not typed, the proposed name.
    private typedName: string | null = null;
    // Member lists as edited, per ready set; a set not yet touched has none.
    private edited: Partial<Record<Preset, MemberDraft[]>> = {};
    private proposed: Partial<Record<Preset, MemberDraft[]>> = {};
    // The team's agent and model as picked; "" = the agent proposed by `backend`, its default model.
    private teamPick: ModelPick = { backend: "", model: "" };
    private picks: Record<number, ModelPick> = {};
    starting = false;
    // The team is on the project; the dialog stays, still starting, until the page has it.
    started = false;
    failure: string | null = null;
    // What an earlier try has made already: never made a second time.
    madeTeamId: string | null = null;
    private madeMembers = new Map<number, string>();
    // Team ids from before the create: a team made by a call whose answer got lost is taken over.
    private teamsBefore: string[] | null = null;
    // The start that counts: a lost connection ends it, though its last call is still sent once the connection is back.
    private attempt = 0;
    private running: Promise<void> = Promise.resolve();

    constructor(readonly projectId: string) {
        for (const set of Object.keys(PRESETS) as Preset[]) {
            this.proposed[set] = PRESETS[set].map(name => ({ key: nextKey++, name, role: t(ROLES[name]) }));
        }
        // madeMembers and teamsBefore are bookkeeping of a start, shown nowhere.
        makeAutoObservable<SetupWizardStore, "madeMembers" | "teamsBefore" | "attempt" | "running">(this, {
            projectId: false, madeMembers: false, teamsBefore: false, attempt: false, running: false,
        });
    }

    private get catalog() {
        return appStore.agent.session.teams;
    }

    get teams() {
        return this.catalog?.teams ?? [];
    }

    get ownTeam() {
        return this.teams.find(x => x.id === this.ownTeamId) ?? null;
    }

    private get takenNames(): Set<string> {
        const own = (x: { id: string }) => x.id === this.madeTeamId || this.spares(this.typedName?.trim()).some(s => s.id === x.id);
        return new Set(this.teams.filter(x => !own(x)).map(x => x.name.trim().toLowerCase()));
    }

    // The empty, unused teams of this name that appeared since this wizard's create: its own, whether or not
    // the answer of the create arrived.
    private spares(name: string | undefined) {
        const before = this.teamsBefore;
        return before ? this.teams.filter(x => x.name === name && !before.includes(x.id) && !x.members.length && !x.used_in.length) : [];
    }

    get teamName(): string {
        if (this.typedName !== null) return this.typedName;
        const project = appStore.project.repository.get(this.projectId)?.value?.name ?? "";
        const base = t("wizard_team_name_default").replace("{project}", project);
        let name = base;
        for (let n = 2; this.takenNames.has(name.toLowerCase()); n++) name = `${base} ${n}`;
        return name;
    }

    get members(): MemberDraft[] {
        if (this.choice === "own") return [];
        return this.edited[this.choice] ?? this.proposed[this.choice]!;
    }

    // The agent the new members work with: a ready one before the others, among those the one used last.
    get backend(): string | null {
        const installed = appStore.agent.session.harnesses?.installed ?? {};
        const ids = Object.keys(installed);
        const ready = ids.filter(id => installed[id].status === "ready");
        const from = ready.length ? ready : ids;
        const last = appStore.account.settings?.agent_last_backend;
        return last && from.includes(last) ? last : from[0] ?? null;
    }

    get agentReady(): boolean {
        const installed = appStore.agent.session.harnesses?.installed ?? {};
        return Object.values(installed).some(h => h.status === "ready");
    }

    // Why Next is disabled on the agent step.
    private get agentBlocked(): string | null {
        if (this.agentReady) return null;
        const catalog = appStore.agent.session.harnesses;
        const nameOf = (id: string) => catalog?.available[id]?.name || catalog?.installed[id]?.info.name || id;
        if (this.installing) return t("wizard_installing_agent").replace("{agent}", nameOf(this.installing));
        const agents = Object.entries(catalog?.installed ?? {});
        if (!agents.length) return t("wizard_no_agent");
        if (agents.some(([, h]) => h.status === "checking")) return t("agents_settings_checking");
        return t("wizard_authenticate_agent").replace("{agent}", nameOf(this.backend!));
    }

    setInstalling(id: string | null) {
        this.installing = id;
    }

    private isInstalled(id: string): boolean {
        return !!appStore.agent.session.harnesses?.installed[id];
    }

    get teamChoice(): ModelPick {
        const { backend, model } = this.teamPick;
        // A picked agent that was removed meanwhile takes its model along.
        if (backend && !this.isInstalled(backend)) return { backend: this.backend ?? "", model: "" };
        return { backend: backend || (this.backend ?? ""), model };
    }

    memberPick(key: number): ModelPick {
        const pick = this.picks[key];
        return pick && (!pick.backend || this.isInstalled(pick.backend)) ? pick : { backend: "", model: "" };
    }

    // A model belongs to its agent: another agent for the team lets the models picked for the old one go.
    setTeamAgent(backend: string) {
        if (backend === this.teamChoice.backend) return;
        this.teamPick = { backend, model: "" };
        for (const pick of Object.values(this.picks)) if (!pick.backend) pick.model = "";
    }

    setTeamModel(model: string) {
        this.teamPick = { backend: this.teamChoice.backend, model };
    }

    setMemberAgent(key: number, backend: string) {
        if (backend !== this.memberPick(key).backend) this.picks[key] = { backend, model: "" };
    }

    setMemberModel(key: number, model: string) {
        this.picks[key] = { backend: this.memberPick(key).backend, model };
    }

    toAgentStep() {
        if (this.starting) return;
        this.step = "agent";
        this.failure = null;
    }

    get nameError(): string | null {
        const name = this.teamName.trim();
        if (!name) return t("wizard_name_empty");
        return this.takenNames.has(name.toLowerCase()) ? t("wizard_name_taken").replace("{name}", name) : null;
    }

    get membersError(): string | null {
        const seen = new Set<string>();
        for (const m of this.members) {
            const name = m.name.trim();
            if (!name) return t("wizard_member_unnamed");
            if (seen.has(name.toLowerCase())) return t("wizard_member_twice").replace("{name}", name);
            seen.add(name.toLowerCase());
        }
        return null;
    }

    get isLastStep(): boolean {
        return this.step === "model" || (this.step === "team" && this.choice === "own");
    }

    // Why Next / Start team is disabled.
    get blocked(): string | null {
        // While starting, the team just made would count as a taken name.
        if (this.starting) return null;
        if (this.step === "agent") return this.agentBlocked;
        if (this.choice === "own") {
            if (!this.ownTeam) return t("wizard_choose_team");
            return this.ownTeam.members.length ? null : t("wizard_team_empty");
        }
        if (this.step === "members" || this.step === "model") {
            if (this.nameError) return this.teamName.trim() ? t("wizard_change_name") : this.nameError;
            if (this.membersError) return this.membersError;
        }
        return this.isLastStep && !this.backend ? t("wizard_no_agent") : null;
    }

    choose(choice: TeamChoice) {
        if (this.starting) return;
        this.choice = choice;
        this.failure = null;
    }

    chooseOwn(teamId: string | null) {
        this.ownTeamId = teamId;
        this.choose("own");
    }

    back() {
        this.step = this.step === "model" ? "members" : this.step === "members" ? "team" : "agent";
        this.failure = null;
    }

    next() {
        if (this.blocked || this.starting) return;
        if (this.isLastStep) this.start();
        else this.step = this.step === "agent" ? "team" : this.step === "team" ? "members" : "model";
    }

    setTeamName(name: string) {
        this.typedName = name;
    }

    private editMembers(change: (list: MemberDraft[]) => MemberDraft[]) {
        if (this.choice !== "own") this.edited[this.choice] = change(this.members);
    }

    setMember(key: number, patch: Partial<Pick<MemberDraft, "name" | "role">>) {
        this.editMembers(list => list.map(m => (m.key === key ? { ...m, ...patch } : m)));
    }

    addMember(name: string, role: string, kb: string) {
        this.editMembers(list => [...list, { key: nextKey++, name, role, kb }]);
    }

    // Named as the agent names a copy, the next free number after it.
    duplicateMember(key: number) {
        const source = this.members.find(m => m.key === key);
        if (!source) return;
        const names = new Set(this.members.map(m => m.name.trim().toLowerCase()));
        const base = `${source.name.trim()} copy`;
        let name = base;
        for (let n = 2; names.has(name.toLowerCase()); n++) name = `${base} ${n}`;
        const copy = { ...source, key: nextKey++, name };
        this.editMembers(list => list.flatMap(m => (m.key === key ? [m, copy] : [m])));
    }

    removeMember(key: number) {
        this.editMembers(list => list.filter(m => m.key !== key));
    }

    // Makes the team and its members (nothing before this), then puts the team on the project.
    // A lost connection shows as a failed start, with "Try again". The next try waits for the call that
    // is still on its way, so it finds what that call made and does not make it once more.
    private start() {
        const attempt = ++this.attempt;
        const previous = this.running;
        this.starting = true;
        this.failure = null;
        const stopWatching = when(() => !appStore.agent.isConnected, () => {
            this.attempt++;
            this.failure = t("wizard_connection_lost");
            this.starting = false;
        });
        this.running = previous.then(() => this.makeAndSetUp(attempt)).catch((e: any) => {
            if (attempt === this.attempt) runInAction(() => { this.failure = e?.message ?? String(e); this.starting = false; });
        }).finally(stopWatching);
    }

    private checkAttempt(attempt: number) {
        if (attempt !== this.attempt) throw new Error("start given up");
    }

    private async makeAndSetUp(attempt: number) {
        this.checkAttempt(attempt);
        const own = this.choice === "own" ? this.ownTeam! : null;
        const teamId = own ? own.id : await this.makeTeam();
        const memberIds = own ? own.members.map(m => m.id) : await this.makeMembers(teamId, attempt);
        this.checkAttempt(attempt);
        if (!own) await this.dropExtraTeams(teamId);
        // A half made team of an earlier try that is not the chosen one goes away.
        if (own) await this.dropMadeTeam(own.id);
        this.checkAttempt(attempt);
        const session = appStore.agent.session;
        const container = session.container;
        const branch = container instanceof ManagedRepositorySessionStore ? container.workspace?.name ?? null : null;
        await session.project!.team!.configure(teamId, memberIds, branch);
        runInAction(() => { this.started = true; });
    }

    // A call whose answer was lost with the connection is sent again once it is back, and the agent does it a
    // second time: a removal then fails although it is done, and a create leaves one more than was asked for.
    private async removeOnce(remove: () => Promise<unknown>, stillThere: () => boolean) {
        try {
            await remove();
        } catch (e) {
            if (stillThere()) throw e;
        }
    }

    private removeMemberOnce(teamId: string, id: string) {
        return this.removeOnce(() => this.catalog.remove_member(teamId, id),
            () => !!this.teams.find(x => x.id === teamId)?.members.some(m => m.id === id));
    }

    // The empty teams of this name that this start made besides its own.
    private async dropExtraTeams(keptId: string) {
        const extra = this.spares(this.teamName.trim()).filter(x => x.id !== keptId);
        for (const { id } of extra) await this.removeOnce(() => this.catalog.remove_team(id), () => this.teams.some(x => x.id === id));
    }

    private async dropMadeTeam(chosenId: string) {
        const id = this.madeTeamId;
        if (!id || id === chosenId) return;
        if (this.teams.some(x => x.id === id && !x.used_in.length)) await this.removeOnce(() => this.catalog.remove_team(id), () => this.teams.some(x => x.id === id));
        runInAction(() => { this.madeTeamId = null; this.madeMembers.clear(); });
    }

    private async makeTeam(): Promise<string> {
        const name = this.teamName.trim();
        let team = this.teams.find(x => x.id === this.madeTeamId)
            ?? this.teams.find(x => this.teamsBefore && !this.teamsBefore.includes(x.id) && x.name === name);
        if (team) {
            if (team.name !== name) await this.catalog.update_team(team.id, name);
            runInAction(() => { this.madeTeamId = team!.id; });
            return team.id;
        }
        this.teamsBefore = this.teams.map(x => x.id);
        this.madeMembers.clear();
        // The typed name stays in the field: the proposed one would move on once the team exists.
        this.setTeamName(name);
        const made: { id: string } = await this.catalog.create_team(name);
        runInAction(() => { this.madeTeamId = made.id; });
        return made.id;
    }

    private async makeMembers(teamId: string, attempt: number): Promise<string[]> {
        const drafts = this.members;
        const team = this.teamChoice;
        for (const [key, id] of [...this.madeMembers]) {
            if (drafts.some(m => m.key === key)) continue;
            await this.removeMemberOnce(teamId, id);
            this.madeMembers.delete(key);
        }
        // A member without an id: made by a call whose answer got lost, or still to add.
        const toAdd = drafts.filter(draft => {
            if (this.madeMembers.has(draft.key)) return false;
            const claimed = new Set(this.madeMembers.values());
            const id = this.teams.find(x => x.id === teamId)?.members.find(m => m.name === draft.name.trim() && !claimed.has(m.id))?.id;
            if (id) this.madeMembers.set(draft.key, id);
            return !id;
        });
        const knowledgeId = (draft: MemberDraft) => draft === drafts[0] ? "lead-simple" : "member-simple";
        const knowledge = await this.startingKnowledge(toAdd.filter(draft => draft.kb === undefined).map(knowledgeId));
        // One after another: the team lists its members in the order they were added.
        for (const draft of toAdd) {
            this.checkAttempt(attempt);
            const kb = draft.kb ?? knowledge.get(knowledgeId(draft));
            const made = await this.catalog.add_member(teamId, draft.name.trim(), draft.role.trim(), kb || undefined) as { id: string };
            this.madeMembers.set(draft.key, made.id);
        }
        // The same member a second time (see removeOnce): it goes before update_member refuses the name.
        const claimed = new Set(this.madeMembers.values());
        for (const draft of drafts) {
            const extra = this.teams.find(x => x.id === teamId)?.members.filter(m => m.name === draft.name.trim() && !claimed.has(m.id)) ?? [];
            for (const m of extra) await this.removeMemberOnce(teamId, m.id);
        }
        this.checkAttempt(attempt);
        // At the same time, sent in the members' order. All are waited for, so none is still on its way at "Try again".
        const updates = await Promise.allSettled(drafts.map(async draft => {
            const pick = this.memberPick(draft.key);
            const model = pick.backend ? pick.model : pick.model || team.model;
            await this.catalog.update_member(teamId, this.madeMembers.get(draft.key)!, draft.name.trim(), draft.role.trim(), "",
                pick.backend || team.backend, model || null);
        }));
        const failed = updates.find((u): u is PromiseRejectedResult => u.status === "rejected");
        if (failed) throw failed.reason;
        return drafts.map(m => this.madeMembers.get(m.key)!);
    }

    // The knowledge the Add member dialog proposes, each file read once; none on an agent that has no such files.
    private async startingKnowledge(ids: string[]): Promise<Map<string, string>> {
        if (!ids.length) return new Map();
        try {
            const files: { id: string }[] = await this.catalog.kb_files();
            const wanted = [...new Set(ids)].filter(id => files.some(f => f.id === id));
            return new Map(await Promise.all(wanted.map(async id => [id, await this.catalog.kb_file(id) as string] as const)));
        } catch (e) {
            if (!isUnknownAgentCall(e, "kb_files")) throw e;
            return new Map();
        }
    }
}

const stores = new Map<string, SetupWizardStore>();

export function setupWizardStore(projectId: string): SetupWizardStore {
    let store = stores.get(projectId);
    if (!store) stores.set(projectId, store = new SetupWizardStore(projectId));
    return store;
}

// The project has its team: show the board, with the chat of the member who takes the first task.
export function finishSetup(projectId: string) {
    const store = stores.get(projectId);
    stores.delete(projectId);
    appStore.state.closeSetupWizard();
    const team = appStore.agent.team;
    if (!store || !team) return;
    const lead = team.members.find(m => m.name.toLowerCase() === "lead") ?? team.members.find(m => m.on);
    appStore.state.showTeamTask(null);
    if (lead) appStore.state.requestMemberChat(lead.member_id);
    else appStore.state.requestSection("team");
}
