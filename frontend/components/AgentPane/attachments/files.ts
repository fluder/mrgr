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

// Width and height of a PNG, GIF, WebP or JPEG as the browser shows it, from the file's first bytes,
// and the JPEG's EXIF orientation. Null when they are not there.
export function imageSize(b: Uint8Array): { w: number; h: number; orientation: number } | null {
    const v = new DataView(b.buffer, b.byteOffset, b.byteLength);
    const tag = (at: number) => String.fromCharCode(...b.subarray(at, at + 4));
    const size = (w: number, h: number, orientation = 1) => ({ w, h, orientation });
    try {
        if (tag(1).startsWith("PNG")) return size(v.getUint32(16), v.getUint32(20));
        if (tag(0).startsWith("GIF")) return size(v.getUint16(6, true), v.getUint16(8, true));
        if (tag(8) === "WEBP") {
            const u24 = (at: number) => v.getUint16(at, true) + (b[at + 2] << 16);
            if (tag(12) === "VP8X") return size(u24(24) + 1, u24(27) + 1);
            if (tag(12) === "VP8 ") return size(v.getUint16(26, true) & 0x3fff, v.getUint16(28, true) & 0x3fff);
            if (tag(12) === "VP8L") {
                const n = v.getUint32(21, true);
                return size((n & 0x3fff) + 1, ((n >>> 14) & 0x3fff) + 1);
            }
        }
        if (v.getUint16(0) !== 0xffd8) return null;
        let orientation = 1;
        for (let at = 2; b[at] === 0xff; at += 2 + v.getUint16(at + 2)) {
            const marker = b[at + 1];
            if (marker === 0xe1 && tag(at + 4) === "Exif") {
                const tiff = at + 10;
                const le = v.getUint16(tiff) === 0x4949;
                const dir = tiff + v.getUint32(tiff + 4, le);
                for (let i = 0; i < v.getUint16(dir, le); i++) {
                    const entry = dir + 2 + 12 * i;
                    if (v.getUint16(entry, le) === 0x0112) orientation = v.getUint16(entry + 8, le);
                }
            }
            if (marker >= 0xc0 && marker <= 0xcf && ![0xc4, 0xc8, 0xcc].includes(marker)) {
                const h = v.getUint16(at + 5), w = v.getUint16(at + 7);
                return orientation >= 5 ? size(h, w, orientation) : size(w, h, orientation);
            }
        }
    } catch { /* cut off before the size */ }
    return null;
}

// The thumbnail as a picture of the full one's size, so it is laid out exactly like it. `thumbSize` is the
// thumbnail's as the browser shows it. An agent may send it turned by the EXIF orientation already or not:
// for the quarter turns its shape tells which, and an unturned one is turned here. Null when that can't be
// told (half turn, mirrored, square) or when the turn is one not done here: never a wrongly turned picture.
export function standInUrl(thumb: string, { w, h, orientation }: { w: number; h: number; orientation: number },
                           thumbSize: { w: number; h: number }): string | null {
    let turn: string | undefined = "";
    let turned = false;  // whether the turn done here swaps the sides
    if (orientation >= 5) {
        if (w === h || thumbSize.w === thumbSize.h) return null;
        if ((thumbSize.w > thumbSize.h) !== (w > h)) {
            turn = ({ 6: `translate(${w}) rotate(90)`, 8: `translate(0 ${h}) rotate(-90)` } as Record<number, string>)[orientation];
            turned = true;
        }
    } else if (orientation !== 1) return null;
    if (turn === undefined) return null;
    const [iw, ih] = turned ? [h, w] : [w, h];
    const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}">`
        + `<image href="${thumb}" width="${iw}" height="${ih}" preserveAspectRatio="none" transform="${turn}"/></svg>`;
    return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}
