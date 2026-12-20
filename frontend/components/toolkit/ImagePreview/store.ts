import { runInAction } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { ImageZoomState } from "./zoom";

const EXT_TO_MIME: Record<string, string> = {
    png: "image/png",
    jpg: "image/jpeg",
    jpeg: "image/jpeg",
    gif: "image/gif",
    webp: "image/webp",
    svg: "image/svg+xml",
    ico: "image/x-icon",
    bmp: "image/bmp",
};

/** Mime type of an image file by its extension; null when the file is not a supported image. */
export function imageMimeType(path: string | null | undefined): string | null {
    if (!path) return null;
    const name = path.split("/").pop() ?? "";
    const dot = name.lastIndexOf(".");
    if (dot < 0) return null;
    return EXT_TO_MIME[name.slice(dot + 1).toLowerCase()] ?? null;
}

export function isImagePath(path: string | null | undefined): boolean {
    return imageMimeType(path) !== null;
}

/** Largest image read for a preview; bigger files make read_file raise. */
export const MAX_IMAGE_BYTES = 10 * 1024 * 1024;

export class ImagePreviewStore {
    path: string = "";
    /** Reads the file's bytes as base64 (read_file of a sandbox session with bytes set); null: no session yet. */
    loader: (() => Promise<string> | null) | null = null;
    /** Bumped by the parent to reload (e.g. the file changed on disk). */
    version: number = 0;

    status: "loading" | "ready" | "error" = "loading";
    src: string = "";
    error: string = "";
    private _seq = 0;

    /** Zoom/pan state, shared with the other image viewers. */
    zoom = new ImageZoomState();

    constructor() {
        initComponentStore(this);
    }

    async load() {
        const seq = ++this._seq;
        const mime = imageMimeType(this.path);
        const call = this.loader?.();
        if (!call || !mime) return;
        try {
            const data = await call;
            if (seq !== this._seq) return;
            runInAction(() => {
                this.src = `data:${mime};base64,${data}`;
                this.status = "ready";
            });
        } catch (e) {
            if (seq !== this._seq) return;
            runInAction(() => {
                this.status = "error";
                this.error = e instanceof Error ? e.message : String(e);
            });
        }
    }
}
