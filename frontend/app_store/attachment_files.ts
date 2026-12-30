// Attachment files downloaded to the page: one download per id, the finished ones kept up to a size cap.
import { action, makeObservable, observable, runInAction } from "mobx";

// Kept in memory, so small enough for a phone (a file is at most 20 MB).
export const CAP_BYTES = 48 * 1024 * 1024;

export type ImageSize = { w: number; h: number; orientation: number };

export interface AttachmentFile {
    id: string;
    received: number;           // bytes so far
    total: number;              // 0 until known
    size: ImageSize | null;     // of a picture, known after its first piece
    blob: Blob | null;          // set when complete, together with url
    url: string | null;
    error: string | null;
    users: number;              // who holds it: not dropped, and its download goes on
    done: Promise<Blob>;
}

// Loads a file; asks `onPiece` after each piece whether to go on.
export type FileLoader = (id: string, onPiece: (received: number, total: number, size: ImageSize | null) => boolean) => Promise<Blob>;

class AttachmentFiles {
    private files = observable.map<string, AttachmentFile>({}, { deep: false });  // oldest first

    constructor() {
        makeObservable(this, { hold: action, release: action, clear: action });
    }

    get(id: string): AttachmentFile | undefined {
        return this.files.get(id);
    }

    // The file, its download started if needed. Every hold needs a release.
    hold(id: string, load: FileLoader): AttachmentFile {
        let file = this.files.get(id);
        if (file) this.files.delete(id);  // to the young end
        else file = this.start(id, load);
        this.files.set(id, file);
        file.users++;
        return file;
    }

    release(file: AttachmentFile) {
        file.users--;
        this.trim();
    }

    // Everything goes: the project is closed or the account signed out.
    clear() {
        this.files.forEach(f => f.url && URL.revokeObjectURL(f.url));
        this.files.clear();
    }

    private start(id: string, load: FileLoader): AttachmentFile {
        const file: AttachmentFile = observable({
            id, received: 0, total: 0, size: null, blob: null, url: null, error: null, users: 0,
            done: null as unknown as Promise<Blob>,
        }, { size: observable.ref, blob: observable.ref, done: false });
        // A microtask later, so that the file is in the map and held when the loader first asks.
        file.done = Promise.resolve().then(() => load(id, (received, total, size) => {
            runInAction(() => { file.received = received; file.total = total; file.size = size; });
            // Nobody waits (or it was cleared): stop between two pieces, so the wanted file goes first.
            return file.users > 0 && this.files.get(id) === file;
        })).then(blob => {
            runInAction(() => {
                if (this.files.get(id) !== file) return;
                file.blob = blob;
                file.url = URL.createObjectURL(blob);
                this.trim();
            });
            return blob;
        }).catch(e => {
            runInAction(() => {
                file.error = e?.message ?? String(e);
                if (this.files.get(id) === file) this.files.delete(id);  // the next hold tries again
            });
            throw e;
        });
        file.done.catch(() => {});  // shown through `error` where nobody awaits it
        return file;
    }

    // Drops the oldest finished files nobody holds until the rest fits the cap.
    private trim() {
        let bytes = 0;
        this.files.forEach(f => { bytes += f.blob?.size ?? 0; });
        for (const [id, f] of Array.from(this.files)) {
            if (bytes <= CAP_BYTES) return;
            if (!f.blob || f.users > 0) continue;
            bytes -= f.blob.size;
            URL.revokeObjectURL(f.url!);
            this.files.delete(id);
        }
    }
}

export const attachmentFiles = new AttachmentFiles();
