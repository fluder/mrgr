import { observable, runInAction } from "mobx";
import { appStore } from "@/app_store";
import type { ProjectTeamStore } from "@/app_store/agent";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import type { TaskEntryData } from "@/app_store/agent/TaskEntry.generated";

const HISTORY_PAGE = 50;
// The most entries the agent gives in one call.
const HISTORY_LIMIT = 100;

// A task sent without its history (with counts instead); an older agent embeds the history and sends no counts.
export const isTaskStub = (task: TeamTaskData) => task.history_count !== undefined;

// The loaded end of a history: its entries from index `start` on.
interface Loaded {
    start: number;
    entries: TaskEntryData[];
    error: string | null;
}

interface Request {
    team: ProjectTeamStore;
    // The newest task object seen (a changed task arrives as a new one), and the one the entries were read for.
    source: TeamTaskData;
    read: TeamTaskData | null;
    older: boolean;
    // Called right before older entries appear, so the view can keep its place.
    beforeOlder?: () => void;
    running: boolean;
}

// Histories of the opened tasks, kept so that a task opened again shows at once.
// The calls for one task run one after another, so pages never overlap or leave a gap.
class TaskHistoryStore {
    private loaded = observable.map<string, Loaded>({}, { deep: false });
    private requests = new Map<string, Request>();

    // null: not here yet.
    entries(task: TeamTaskData): TaskEntryData[] | null {
        if (!isTaskStub(task)) return task.history;
        if (!task.history_count) return [];
        const loaded = this.loaded.get(this.key(task.id));
        return loaded && loaded.start >= 0 ? loaded.entries : null;
    }

    // Index of the first of entries() in the whole history.
    start(task: TeamTaskData): number {
        if (!isTaskStub(task) || !task.history_count) return 0;
        return Math.max(0, this.loaded.get(this.key(task.id))?.start ?? 0);
    }

    error(task: TeamTaskData): string | null {
        return this.loaded.get(this.key(task.id))?.error ?? null;
    }

    // Reads the newest page; after a change of the task, everything that is loaded again.
    load(team: ProjectTeamStore, task: TeamTaskData, retry = false) {
        if (!isTaskStub(task) || !task.history_count) return;
        const key = this.key(task.id);
        const request = this.requests.get(key) ?? { team, source: task, read: null, older: false, running: false };
        this.requests.set(key, request);
        const changed = request.source !== task;
        Object.assign(request, { team, source: task });
        // A failed read is tried again only when asked for, or for a changed task.
        const error = this.loaded.get(key)?.error;
        if (error && !retry && !changed) return;
        if (error) runInAction(() => { this.loaded.set(key, { ...this.loaded.get(key)!, error: null }); });
        this.run(key, request);
    }

    // Reads the page before the loaded entries.
    loadOlder(team: ProjectTeamStore, task: TeamTaskData, beforeOlder: () => void) {
        const request = this.requests.get(this.key(task.id));
        if (!request || request.older || !this.start(task)) return;
        Object.assign(request, { older: true, beforeOlder });
        this.load(team, task, true);
    }

    private async run(key: string, request: Request) {
        if (request.running) return;
        request.running = true;
        try {
            while (request.read !== request.source || request.older) {
                const { team, source, older } = request;
                const cached = this.loaded.get(key);
                const have = cached && cached.start >= 0 ? cached : null;
                const count = source.history_count;
                let start = have ? Math.min(have.start, count) : Math.max(0, count - HISTORY_PAGE);
                if (older) start = Math.max(0, start - HISTORY_PAGE);
                // An unchanged task only needs the older page.
                const prepend = older && have && request.read === source;
                let entries = await this.range(team, source.id, start, prepend ? have.start : count);
                if (prepend) entries = entries.concat(have.entries);
                if (older) request.beforeOlder?.();
                request.older = false;
                request.read = source;
                runInAction(() => { this.loaded.set(key, { start, entries, error: null }); });
            }
        } catch (e: any) {
            request.older = false;
            request.read = null;
            const cached = this.loaded.get(key) ?? { start: -1, entries: [] };
            runInAction(() => { this.loaded.set(key, { ...cached, error: e?.message ?? String(e) }); });
        } finally {
            request.running = false;
        }
    }

    // Entries [from, to), in as many calls as needed.
    private async range(team: ProjectTeamStore, taskId: string, from: number, to: number): Promise<TaskEntryData[]> {
        let entries: TaskEntryData[] = [];
        for (let end = to; end > from;) {
            const page: { items: TaskEntryData[] } = await team.task_history(taskId, end, Math.min(HISTORY_LIMIT, end - from));
            if (!page.items.length) break;
            entries = page.items.concat(entries);
            end -= page.items.length;
        }
        return entries;
    }

    private key(taskId: string): string {
        return `${appStore.agent.session.project?.path ?? ""}\n${taskId}`;
    }
}

export const taskHistoryStore = new TaskHistoryStore();
