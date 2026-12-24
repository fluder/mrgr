import { makeAutoObservable, runInAction } from "mobx";
import { appStore } from "@/app_store";
import type { ProjectTeamStore } from "@/app_store/agent/ProjectTeam.generated";
import { repoNameFromUrl } from "@/components/sections/DashboardSection/store";
import { t } from "@/i18n";

// One other project the linked-projects call offers: cloned, with a team.
export type LinkableProject = { repo_url: string; team_name: string; contact: string | null };

// A row of the list; `limit` is null while the link is off, `gone`: linked, but no longer offered.
export type LinkRow = { url: string; name: string; on: boolean; limit: number | null; contact: string | null; gone: boolean };

// The contact choice that picks nobody.
export const AUTOMATIC = "automatic";

// The links of this project to other ones, as the project team dialog edits them: a change is kept here until the
// dialog's Save sends it.
export class ProjectLinksStore {
    linkable: LinkableProject[] | null = null;
    loadError: string | null = null;
    contactError: string | null = null;
    switchErrors: Record<string, string> = {};
    limitErrors: Record<string, string> = {};
    // Unsaved edits; a value equal to the saved one is no edit.
    private _on: Record<string, boolean> = {};
    private _limit: Record<string, number> = {};
    private _contact: string | null = null;  // a member id or AUTOMATIC

    constructor(private team: ProjectTeamStore) {
        makeAutoObservable<ProjectLinksStore, "team">(this, { team: false }, { autoBind: true });
    }

    // A picked member that is switched off counts as automatic: that is who writes then.
    private get savedContact(): string {
        const picked = this.team.picked_contact;
        return picked && picked === this.team.contact ? picked : AUTOMATIC;
    }

    get contact(): string { return this._contact ?? this.savedContact; }

    get dirty(): boolean {
        return this._contact !== null || Object.keys(this._on).length > 0 || Object.keys(this._limit).length > 0;
    }

    // The saved link per other project.
    private get linked() {
        const mine = appStore.agent.session.project?.managed_repo_url;
        return new Map((this.team.links ?? []).map(l => [l.projects.find(u => u !== mine) ?? "", l]));
    }

    get rows(): LinkRow[] {
        if (this.linkable === null && this.loadError === null) return [];
        const linked = this.linked;
        const offered = new Map((this.linkable ?? []).map(p => [p.repo_url, p]));
        return [...new Set([...offered.keys(), ...linked.keys()])].map(url => ({
            url,
            name: appStore.project.findByRepoUrl(url)?.name ?? repoNameFromUrl(url),
            on: this._on[url] ?? linked.has(url),
            limit: this._limit[url] ?? linked.get(url)?.limit ?? null,
            contact: offered.get(url)?.contact ?? null,
            gone: this.linkable !== null && !offered.has(url),
        }));
    }

    load(repoUrls: string[]) {
        this.team.linkable_projects(repoUrls)
            .then((list: LinkableProject[]) => runInAction(() => { this.linkable = list; this.loadError = null; }))
            .catch((e: any) => runInAction(() => { this.loadError = e?.message ?? String(e); }));
    }

    setContact(choice: string) {
        this._contact = choice === this.savedContact ? null : choice;
        this.contactError = null;
    }

    setOn(url: string, on: boolean) {
        if (on === this.linked.has(url)) delete this._on[url];
        else this._on[url] = on;
        delete this.switchErrors[url];
    }

    // null = no number in the field: the saved limit stays.
    setLimit(url: string, limit: number | null) {
        if (limit === null || limit === this.linked.get(url)?.limit) delete this._limit[url];
        else this._limit[url] = limit;
        delete this.limitErrors[url];
    }

    // Refuse a limit below the declared minimum before the dialog's Save sends anything: marks the rows and throws.
    checkLimits(min: number) {
        const low = Object.entries(this._limit).filter(([url, limit]) => limit < min && (this._on[url] ?? this.linked.has(url)));
        for (const [url] of low) this.limitErrors[url] = t("team_links_limit_min").replace("{min}", String(min));
        if (low.length) throw new Error(t("ts_row_errors"));
    }

    // Send the edits. A refused one stays in its field under the backend's message, and this throws.
    // `defaultLimit`: what the field shows for a link that is off.
    async save(defaultLimit: number) {
        let refused = false;
        const send = async (call: () => Promise<unknown>, done: () => void, failed: (error: string) => void) => {
            try {
                await call();
                runInAction(done);
                return true;
            } catch (e: any) {
                refused = true;
                runInAction(() => failed(e?.message ?? String(e)));
                return false;
            }
        };
        const contact = this._contact;
        const limits = Object.entries(this._limit).filter(([url]) => this._on[url] === undefined && this.linked.has(url));
        if (contact !== null) {
            await send(() => this.team.set_contact(contact === AUTOMATIC ? null : contact),
                () => { this._contact = null; }, error => { this.contactError = error; });
        }
        const sendLimit = (url: string, limit: number, done: () => void) =>
            send(() => this.team.set_link_limit(url, limit), done, error => { this.limitErrors[url] = error; });
        for (const [url, on] of Object.entries(this._on)) {
            // The limit kept for a link that is off is not told to the UI: the shown one is sent, before the switch.
            if (on && !await sendLimit(url, this._limit[url] ?? defaultLimit, () => {})) continue;
            await send(() => this.team.set_link(url, on),
                () => { delete this._on[url]; if (on) delete this._limit[url]; }, error => { this.switchErrors[url] = error; });
        }
        for (const [url, limit] of limits) {
            await sendLimit(url, limit, () => { delete this._limit[url]; });
        }
        if (refused) throw new Error(t("ts_row_errors"));
    }
}
