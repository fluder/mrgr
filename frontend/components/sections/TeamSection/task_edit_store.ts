import { makeAutoObservable, runInAction } from "mobx";
import { t } from "@/i18n";
import type { ProjectTeamStore } from "@/app_store/agent";
import { MilkdownEditorStore } from "@/components/toolkit/MilkdownEditor/store";
import type { Node } from "@milkdown/kit/prose/model";
import { MAX_FILE_BYTES, MAX_FILES, formatSize, uniqueName } from "@/components/AgentPane/attachments/files";
import { uploadAttachment } from "@/components/AgentPane/attachments/api";
import type { TeamTaskData } from "@/app_store/agent/TeamTask.generated";
import { isTaskStub } from "./task_history_store";
import { taskTextsStore, type DescriptionVersion } from "./task_texts_store";
import { attachmentIdsIn, attachmentSrc, resolveAttachmentImage } from "@/components/AgentPane/attachments/store";

// One Markdown text being written for a task (a new comment, or the edited description): the editor,
// the text so far and the images added to it. Pictures are uploaded when they are added and refer to
// the text as `![name](attachment:<id>)`.
export class TaskTextDraft {
    text: string = "";
    editor: MilkdownEditorStore;
    // Changes with every new editor, so the view mounts a fresh one.
    editorKey: number = 0;
    pending: number = 0;
    error: string | null = null;
    private _names = new Set<string>();
    // Ids of the pictures uploaded for this text (pictures kept from a saved text are not in it).
    private _uploaded = new Set<string>();

    constructor(initial: string = "") {
        this.text = initial;
        this.editor = this._newEditor();
        makeAutoObservable<TaskTextDraft, "_names" | "_uploaded">(this, { editor: false, _names: false, _uploaded: false });
    }

    get uploading(): boolean {
        return this.pending > 0;
    }

    get isEmpty(): boolean {
        return !this.text.trim();
    }

    setText(text: string) {
        this.text = text;
    }

    // Empty editor with `text`; the old one goes away with its view.
    reset(text: string = "") {
        this.text = text;
        this.error = null;
        this._names.clear();
        this._uploaded.clear();
        this.editor = this._newEditor();
        this.editorKey++;
    }

    // After a send of `sent`: empties the editor, but keeps what was typed or added since.
    clearSent(sent: Node | undefined) {
        const now = this.editor.snapshot();
        if (!sent || !now || (now.doc.eq(sent) && !this.pending)) {
            this.reset();
            return;
        }
        this.editor.removeStart(sent);
        this.text = this.editor.snapshot()?.markdown ?? this.text;
    }

    // Uploads each picture and puts it into the text at the cursor.
    async addImages(files: File[]) {
        this.error = null;
        for (const file of files) {
            if (!file.type.startsWith("image/")) {
                this.error = t("team_task_images_only");
                continue;
            }
            if (this._names.size + this.pending >= MAX_FILES) {
                this.error = t("attach_too_many").replace("{max}", String(MAX_FILES));
                break;
            }
            if (file.size > MAX_FILE_BYTES) {
                this.error = t("attach_too_big").replace("{name}", file.name).replace("{max}", formatSize(MAX_FILE_BYTES));
                continue;
            }
            const name = uniqueName(file.name || "image.png", this._names);
            this._names.add(name);
            this.pending++;
            try {
                const done = await uploadAttachment(file, name, () => {});
                this._uploaded.add(done.id);
                runInAction(() => { this.editor.insertImage(attachmentSrc(done.id), name); });
            } catch (e: any) {
                runInAction(() => { this._names.delete(name); this.error = e?.message ?? String(e); });
            } finally {
                runInAction(() => { this.pending--; });
            }
        }
    }

    // What goes to the backend: the text with each new picture referred to by its place in `files`
    // (attachment:1, attachment:2, ...), and the ids of those pictures.
    get payload(): { text: string; files: string[] } {
        const files = attachmentIdsIn(this.text).filter(id => this._uploaded.has(id));
        const text = this.text.trim().replace(/attachment:([^)\s]+)/g, (whole, id) => {
            const n = files.indexOf(id);
            return n < 0 ? whole : attachmentSrc(String(n + 1));
        });
        return { text, files };
    }

    private _newEditor(): MilkdownEditorStore {
        const editor = new MilkdownEditorStore();
        editor.compact = true;
        editor.resolveImage = resolveAttachmentImage;
        editor.onFiles = files => this.addImages(files);
        return editor;
    }
}

// What the user is writing on one task page: the comment box and the description editor.
export class TaskEditStore {
    comment = new TaskTextDraft();
    description = new TaskTextDraft();
    editingDescription: boolean = false;
    sending: boolean = false;
    saving: boolean = false;
    error: string | null = null;
    // Versions list open, and the old version shown instead of the current text (its number).
    versionsOpen: boolean = false;
    viewedVersion: number | null = null;
    // Tags being added (true) or removed (false) right now, by tag.
    tagSaves: Map<string, boolean> = new Map();
    tagError: string | null = null;
    // The description texts the editor's content may replace: the one it was opened on, and after a
    // save the one sent (with the one before it, until the task update arrives).
    private _bases: string[] = [];

    constructor(private _team: ProjectTeamStore, readonly taskId: string) {
        makeAutoObservable<TaskEditStore, "_team" | "_bases">(this, { _team: false, _bases: false, comment: false, description: false });
    }

    get task(): TeamTaskData | undefined {
        return this._team.tasks.find(x => x.id === this.taskId);
    }

    // The task's tags, with the ones still being saved.
    get tags(): { tag: string; pending: boolean }[] {
        const saved = this.task?.tags ?? [];
        const adding = [...this.tagSaves].filter(([tag, add]) => add && !saved.includes(tag)).map(([tag]) => tag);
        return [...saved, ...adding].map(tag => ({ tag, pending: this.tagSaves.has(tag) }));
    }

    // Tags used on any task, open or closed, that this one doesn't have.
    get tagSuggestions(): string[] {
        const used = new Set(this._team.tasks.flatMap(x => x.tags ?? []));
        for (const { tag } of this.tags) used.delete(tag);
        return [...used].sort();
    }

    get versions(): DescriptionVersion[] {
        return (this.task && taskTextsStore.get(this.task).description_versions) || [];
    }

    // The versions are still to be read (only asked for while their list is open).
    get versionsMissing(): boolean {
        return !!this.task && taskTextsStore.get(this.task).description_versions === undefined;
    }

    // How many there are, known without their texts.
    get versionCount(): number {
        return this.task?.texts_left_out?.includes("description_versions")
            ? this.task.description_version_count : this.versions.length;
    }

    // When and by whom the current text was written.
    get lastVersion(): { at: string; who: string } | null {
        const task = this.task;
        if (task?.texts_left_out?.includes("description_versions")) {
            return task.description_version_at ? { at: task.description_version_at, who: task.description_version_by } : null;
        }
        return this.versions[this.versions.length - 1] ?? null;
    }

    get edited(): boolean {
        const task = this.task;
        if (!task) return false;
        return isTaskStub(task) ? task.description_edited : task.history.some(h => h.event === "edited");
    }

    // The old version being read; null while the current text is shown (or the version is gone).
    get viewed(): DescriptionVersion | null {
        const last = this.versions.length;
        const v = this.versions.find(x => x.n === this.viewedVersion);
        return v && v.n !== last ? v : null;
    }

    toggleVersions() {
        this.versionsOpen = !this.versionsOpen;
        if (!this.versionsOpen) this.viewedVersion = null;
    }

    viewVersion(n: number | null) {
        this.viewedVersion = n;
    }

    // Unsaved text: the page asks before it is left.
    get dirty(): boolean {
        return !this.comment.isEmpty || this.editingDescription;
    }

    get canSend(): boolean {
        return !this.comment.isEmpty && !this.comment.uploading && !this.sending;
    }

    get canSaveDescription(): boolean {
        return this.editingDescription && !this.description.isEmpty && !this.description.uploading && !this.saving;
    }

    async sendComment() {
        if (!this.canSend) return;
        this.error = null;
        this.sending = true;
        try {
            const sent = this.comment.editor.snapshot();
            if (sent) this.comment.setText(sent.markdown);
            const { text, files } = this.comment.payload;
            await this._team.ui_comment_task(this.taskId, text, files);
            runInAction(() => this.comment.clearSent(sent?.doc));
        } catch (e: any) {
            runInAction(() => { this.error = e?.message ?? String(e); });
        } finally {
            runInAction(() => { this.sending = false; });
        }
    }

    addTag(tag: string) {
        return this._saveTag(tag.trim(), true);
    }

    removeTag(tag: string) {
        return this._saveTag(tag, false);
    }

    startEditingDescription(current: string) {
        this.error = null;
        this.viewedVersion = null;
        this.description.reset(current);
        this._bases = [current];
        this.editingDescription = true;
    }

    cancelEditingDescription() {
        this.editingDescription = false;
        this.description.reset();
        this.error = null;
    }

    async saveDescription() {
        if (!this.canSaveDescription) return;
        this.error = null;
        // Changed by somebody else since: say so and keep the text; the next save replaces theirs.
        const task = this.task;
        // Closed meanwhile: its row came without the text, read it before comparing.
        if (task?.texts_left_out?.includes("description")) {
            this.saving = true;
            const read = await taskTextsStore.refresh(this._team, task);
            runInAction(() => { this.saving = false; });
            if (!read) {
                runInAction(() => { this.error = taskTextsStore.error(task); });
                return;
            }
        }
        const current = (this.task && taskTextsStore.get(this.task).description) ?? "";
        if (!this._bases.includes(current)) {
            this._bases = [current];
            this.error = t("team_task_description_conflict");
            return;
        }
        this.saving = true;
        try {
            const sent = this.description.editor.snapshot();
            if (sent) this.description.setText(sent.markdown);
            const saved = this.description.text.trim();
            const { text, files } = this.description.payload;
            await this._team.ui_set_task_description(this.taskId, text, files);
            runInAction(() => {
                this._bases = [saved, current];
                // Typed or added during the save: the editor stays, the next save takes it.
                const now = this.description.editor.snapshot();
                if (sent && now && (!now.doc.eq(sent.doc) || this.description.uploading)) {
                    this.description.setText(now.markdown);
                    return;
                }
                this.editingDescription = false;
                this.description.reset();
            });
        } catch (e: any) {
            runInAction(() => { this.error = e?.message ?? String(e); });
        } finally {
            runInAction(() => { this.saving = false; });
        }
    }

    // The server checks the tag; its error is shown as it is.
    private async _saveTag(tag: string, add: boolean) {
        if (!tag || this.tagSaves.has(tag)) return;
        this.tagError = null;
        this.tagSaves.set(tag, add);
        try {
            await this._team.task_tag("user", this.taskId, [tag], !add);
        } catch (e: any) {
            runInAction(() => { this.tagError = e?.message ?? String(e); });
        } finally {
            runInAction(() => { this.tagSaves.delete(tag); });
        }
    }
}
