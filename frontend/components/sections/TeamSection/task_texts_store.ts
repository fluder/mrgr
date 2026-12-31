import { observable, runInAction } from "mobx";
import { appStore } from "@/app_store";
import type { ProjectTeamStore } from "@/app_store/agent";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import type { TaskEntryData } from "@/app_store/agent/TaskEntry.generated";
import type { AttachmentData } from "@/components/AgentPane/attachments/api";
import { isTaskStub } from "./task_history_store";

// One saved text of a task's description.
export interface DescriptionVersion {
    n: number;
    at: string;
    who: string;
    text: string;
    attachments: AttachmentData[];
}

// The long texts of a task, which a row may come without (named in its texts_left_out).
export interface TaskTexts {
    description: string;
    description_versions: DescriptionVersion[];
    description_comment: TaskEntryData | null;
    note: string;
}
type Field = keyof TaskTexts;
const FIELDS: Field[] = ["description", "description_versions", "description_comment", "note"];

const leftOut = (task: TeamTaskData, field: Field) => !!task.texts_left_out?.includes(field);

// Versions of the description, oldest first: the text given at creation, the first set and every edit
// (all kept in the task's history). A description with no such entry is one version by the owner.
function descriptionVersions(task: TeamTaskData): DescriptionVersion[] {
    if (isTaskStub(task)) return task.description_versions;
    const found = task.history
        .filter(h => h.event === "described" || h.event === "edited" || (h.event === "created" && !!h.text.trim()))
        .map((h, i) => ({ n: i + 1, at: h.at, who: h.actor, text: h.text, attachments: h.attachments ?? [] }));
    if (found.length || !task.description) return found;
    return [{ n: 1, at: task.created_at, who: task.owner, text: task.description, attachments: task.attachments ?? [] }];
}

const fromRow = (task: TeamTaskData, field: Field) => field === "description_versions" ? descriptionVersions(task) : task[field];

// The last known texts of a task, each with the stamp (texts_rev) of the row or answer it came with.
interface Loaded {
    values: Partial<TaskTexts>;
    revs: Partial<Record<Field, string>>;
    error: string | null;
}

interface Request {
    team: ProjectTeamStore;
    // The newest task object seen (a changed task arrives as a new one), and the one the texts were read for.
    source: TeamTaskData;
    read: TeamTaskData | null;
    versions: boolean;
    running: Promise<void> | null;
}

// Texts of the opened tasks, loaded when a row left them out. A text once seen stays shown until the
// newer one is here, also when the task's row stops carrying it (the task got closed).
class TaskTextsStore {
    private loaded = observable.map<string, Loaded>({}, { deep: false });
    private requests = new Map<string, Request>();

    // A field that is not here yet is undefined.
    get(task: TeamTaskData): Partial<TaskTexts> {
        const cached = this.loaded.get(this.key(task.id))?.values;
        const texts: any = {};
        for (const field of FIELDS) texts[field] = leftOut(task, field) ? cached?.[field] : fromRow(task, field);
        return texts;
    }

    // The fields to load for the page: the versions only while their list is open.
    wanted(task: TeamTaskData, versions: boolean): Field[] {
        return FIELDS.filter(f => leftOut(task, f) && (versions || f !== "description_versions"));
    }

    // The page has no text to show yet (old versions aside).
    missing(task: TeamTaskData): boolean {
        const texts = this.get(task);
        return this.wanted(task, false).some(f => texts[f] === undefined);
    }

    error(task: TeamTaskData): string | null {
        return this.loaded.get(this.key(task.id))?.error ?? null;
    }

    // Loads what the row left out and is not here in its current state.
    load(team: ProjectTeamStore, task: TeamTaskData, versions: boolean, retry = false): Promise<void> {
        this.keep(task);
        if (!this.stale(task, versions)) return Promise.resolve();
        const key = this.key(task.id);
        const request = this.requests.get(key) ?? { team, source: task, read: null, versions, running: null };
        this.requests.set(key, request);
        const changed = request.source !== task;
        Object.assign(request, { team, source: task, versions });
        // A failed read is tried again only when asked for, or for a changed task.
        const error = this.loaded.get(key)?.error;
        if (error && !retry && !changed) return Promise.resolve();
        if (error) runInAction(() => { this.loaded.set(key, { ...this.loaded.get(key)!, error: null }); });
        request.running ??= this.run(key, request).finally(() => { request.running = null; });
        return request.running;
    }

    // Loads the current description; false when that failed.
    async refresh(team: ProjectTeamStore, task: TeamTaskData): Promise<boolean> {
        await this.load(team, task, false, true);
        return !this.stale(task, false) || !this.error(task);
    }

    // Remembers the texts a row does carry.
    private keep(task: TeamTaskData) {
        const key = this.key(task.id);
        const cached = this.loaded.get(key);
        const values: any = { ...cached?.values };
        const revs = { ...cached?.revs };
        for (const field of FIELDS) {
            if (leftOut(task, field)) continue;
            values[field] = fromRow(task, field);
            revs[field] = task.texts_rev;
        }
        runInAction(() => { this.loaded.set(key, { values, revs, error: cached?.error ?? null }); });
    }

    private stale(task: TeamTaskData, versions: boolean): boolean {
        const revs = this.loaded.get(this.key(task.id))?.revs;
        return this.wanted(task, versions).some(f => revs?.[f] !== task.texts_rev);
    }

    // Once more when the task changed during the call, unless the answer already has that change.
    private async run(key: string, request: Request) {
        try {
            while (request.read !== request.source && this.stale(request.source, request.versions)) {
                const { team, source } = request;
                const answer: TaskTexts & { texts_rev: string } = await team.task_texts(source.id);
                request.read = source;
                const values: any = {};
                const revs: Partial<Record<Field, string>> = {};
                for (const field of FIELDS) {
                    values[field] = answer[field];
                    revs[field] = answer.texts_rev;
                }
                runInAction(() => { this.loaded.set(key, { values, revs, error: null }); });
            }
        } catch (e: any) {
            request.read = null;
            const cached = this.loaded.get(key) ?? { values: {}, revs: {} };
            runInAction(() => { this.loaded.set(key, { ...cached, error: e?.message ?? String(e) }); });
        }
    }

    private key(taskId: string): string {
        return `${appStore.agent.session.project?.path ?? ""}\n${taskId}`;
    }
}

export const taskTextsStore = new TaskTextsStore();
