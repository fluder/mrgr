// Attachment limits and pure helpers. No state here.

export const MAX_FILE_BYTES = 20 * 1024 * 1024;
export const MAX_FILES = 10;

// Image types shown as thumbnails (and passed inline to agents that support images).
const IMAGE_MIMES = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);

export function isImage(mime: string): boolean {
    return IMAGE_MIMES.has(mime);
}

// 830 B, 12 KB, 3.4 MB.
export function formatSize(bytes: number): string {
    if (bytes < 1024) return `${bytes} B`;
    const kb = bytes / 1024;
    if (kb < 1024) return `${Math.round(kb)} KB`;
    const mb = kb / 1024;
    return `${mb < 10 ? mb.toFixed(1) : Math.round(mb)} MB`;
}

// Files of one message are stored as <message-id>/<name>, so names must differ:
// "image.png" taken -> "image (2).png".
export function uniqueName(name: string, taken: Set<string>): string {
    if (!taken.has(name)) return name;
    const dot = name.lastIndexOf(".");
    const [base, ext] = dot > 0 ? [name.slice(0, dot), name.slice(dot)] : [name, ""];
    for (let n = 2; ; n++) {
        const candidate = `${base} (${n})${ext}`;
        if (!taken.has(candidate)) return candidate;
    }
}
