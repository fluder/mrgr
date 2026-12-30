import { makeAutoObservable, observable, runInAction } from "mobx";
import { t } from "@/i18n";
import { attachmentFiles } from "@/app_store/attachment_files";
import { MAX_FILE_BYTES, MAX_FILES, formatSize, isImage, uniqueName } from "./files";
import { AttachmentData, downloadAttachment, fetchThumbnail, uploadAttachment } from "./api";

// A file picked for the next message, not sent yet.
export interface DraftFile {
    id: string;
    file: File;
    name: string;               // unique within the draft
    previewUrl: string | null;  // object URL for image thumbnails
    sent: number;               // bytes uploaded so far
}

let nextId = 0;

// Files attached to one prompt box (an agent tab or a member chat) until it is sent.
export class AttachmentDraft {
    files: DraftFile[] = [];
    error: string | null = null;
    uploading: boolean = false;
    // Already uploaded files handed back (e.g. by Stop): sent by id, nothing to upload.
    restored: AttachmentData[] = [];

    constructor() {
        makeAutoObservable(this);
    }

    get isEmpty(): boolean {
        return this.files.length === 0 && this.restored.length === 0;
    }

    // Adds what fits the limits; the first refused file sets `error`.
    add(list: Iterable<File>) {
        if (this.uploading) return;
        this.error = null;
        for (const file of list) {
            if (this.files.some(f => f.file === file)) continue;
            if (this.files.length >= MAX_FILES) {
                this.error = t("attach_too_many").replace("{max}", String(MAX_FILES));
                break;
            }
            if (file.size > MAX_FILE_BYTES) {
                this.error = t("attach_too_big").replace("{name}", file.name).replace("{max}", formatSize(MAX_FILE_BYTES));
                continue;
            }
            const name = uniqueName(file.name || "file", new Set(this.files.map(f => f.name)));
            const previewUrl = isImage(file.type) ? URL.createObjectURL(file) : null;
            this.files.push({ id: String(++nextId), file, name, previewUrl, sent: 0 });
        }
    }

    remove(id: string) {
        if (this.uploading) return;
        const f = this.files.find(x => x.id === id);
        if (f?.previewUrl) URL.revokeObjectURL(f.previewUrl);
        this.files = this.files.filter(x => x.id !== id);
        this.error = null;
    }

    removeRestored(id: string) {
        if (this.uploading) return;
        this.restored = this.restored.filter(a => a.id !== id);
    }

    restore(items: AttachmentData[]) {
        const have = new Set(this.restored.map(a => a.id));
        this.restored.push(...items.filter(a => !have.has(a.id)));
    }

    clear() {
        this.restored = [];
        this.files.forEach(f => f.previewUrl && URL.revokeObjectURL(f.previewUrl));
        this.files = [];
        this.error = null;
    }

    // Uploads every file and returns their ids; on failure keeps the files, sets `error`, rethrows.
    async upload(): Promise<string[]> {
        this.uploading = true;
        this.error = null;
        try {
            const ids: string[] = this.restored.map(a => a.id);
            for (const f of this.files) {
                const done = await uploadAttachment(f.file, f.name, sent => runInAction(() => { f.sent = sent; }));
                ids.push(done.id);
            }
            return ids;
        } catch (e: any) {
            runInAction(() => {
                this.error = e?.message ?? String(e);
                this.files.forEach(f => { f.sent = 0; });
            });
            throw e;
        } finally {
            runInAction(() => { this.uploading = false; });
        }
    }
}

// Thumbnails of sent attachments, fetched once per id. Whole files are not kept (up to 20 MB each).
class AttachmentCache {
    thumbnails = observable.map<string, string>();
    failed = observable.map<string, string>();
    // Natural sizes of the thumbnails on screen: a picture too small to be scaled down has its own.
    readonly thumbnailSizes = new Map<string, { w: number; h: number }>();
    private _loading = new Set<string>();

    thumbnail(a: AttachmentData): string | null {
        const url = this.thumbnails.get(a.id);
        if (url || !a.image || this._loading.has(a.id) || this.failed.has(a.id)) return url ?? null;
        this._loading.add(a.id);
        fetchThumbnail(a.id)
            .then(u => runInAction(() => { this.thumbnails.set(a.id, u); }))
            .catch((e: any) => runInAction(() => { this.failed.set(a.id, e?.message ?? String(e)); }))
            .finally(() => this._loading.delete(a.id));
        return null;
    }
}

export const attachmentCache = new AttachmentCache();

// How long a downloaded file's object URL lives (the opened tab has loaded it by then).
const FILE_URL_TTL_MS = 60_000;

// Opens an image in a new tab or saves a file. The tab is opened before the download
// starts, inside the click, so popup blockers let it through.
export async function openAttachment(a: AttachmentData, mode: "open" | "save") {
    const tab = mode === "open" ? window.open("", "_blank") : null;
    try {
        const file = attachmentFiles.hold(a.id, downloadAttachment);
        const url = URL.createObjectURL(await file.done.finally(() => attachmentFiles.release(file)));
        setTimeout(() => URL.revokeObjectURL(url), FILE_URL_TTL_MS);
        if (tab) {
            tab.location.href = url;
            return;
        }
        const link = document.createElement("a");
        link.href = url;
        link.download = a.name;
        link.click();
    } catch (e) {
        tab?.close();
        throw e;
    }
}

// ── Attachments referenced from Markdown text: ![name](attachment:<id>) ──────────────

const ATTACHMENT_SCHEME = "attachment:";
const ATTACHMENT_REF = /!\[[^\]]*\]\(attachment:([^)\s]+)\)/g;

export function attachmentSrc(id: string): string {
    return ATTACHMENT_SCHEME + id;
}

export function attachmentIdOf(src: string | undefined): string | null {
    return src && src.startsWith(ATTACHMENT_SCHEME) ? src.slice(ATTACHMENT_SCHEME.length) : null;
}

// Ids of the attachments the text refers to, in order, once each.
export function attachmentIdsIn(text: string): string[] {
    return Array.from(new Set(Array.from(text.matchAll(ATTACHMENT_REF), m => m[1])));
}

const thumbnailLoads = new Map<string, Promise<string>>();

// Thumbnail data URL for an `attachment:` source (null for any other source).
export function resolveAttachmentImage(src: string): Promise<string | null> {
    const id = attachmentIdOf(src);
    if (!id) return Promise.resolve(null);
    let load = thumbnailLoads.get(id);
    if (!load) {
        load = fetchThumbnail(id);
        load.catch(() => thumbnailLoads.delete(id));
        thumbnailLoads.set(id, load);
    }
    return load;
}

// Which image of a message's gallery is open (null: closed). Pure state, the views only render it.
export class GalleryState {
    index: number | null = null;

    constructor(public count: () => number) {
        makeAutoObservable(this);
    }

    open(i: number) { this.index = i; }
    close() { this.index = null; }
    step(d: 1 | -1) {
        if (this.index === null) return;
        const n = this.count();
        if (n > 0) this.index = (this.index + d + n) % n;
    }
}
