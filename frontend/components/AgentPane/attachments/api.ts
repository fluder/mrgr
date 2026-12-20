// Attachment RPCs: upload and download in pieces.
// The generated methods return `any`, so the shapes of their results are spelled out here.
import { appStore } from "@/app_store";
import type { AttachmentData } from "@/app_store/agent/Attachment.generated";

export type { AttachmentData };

// Upload and download go in pieces of at most this many raw bytes.
const PIECE_BYTES = 4 * 1024 * 1024;

function project() {
    const p = appStore.agent.session.project;
    if (!p) throw new Error("No project");
    return p;
}

function blobToBase64(blob: Blob): Promise<string> {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(String(reader.result).replace(/^data:[^,]*,/, ""));
        reader.onerror = () => reject(reader.error);
        reader.readAsDataURL(blob);
    });
}

function base64ToBytes(b64: string): Uint8Array<ArrayBuffer> {
    const bin = atob(b64);
    const bytes = new Uint8Array(bin.length);
    for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return bytes;
}

// Uploads one file; onProgress gets the bytes sent so far.
export async function uploadAttachment(file: File, name: string, onProgress: (sent: number) => void): Promise<AttachmentData> {
    const p = project();
    const id: string = await p.begin_attachment(name, file.type || "application/octet-stream", file.size);
    for (let offset = 0; offset < file.size; offset += PIECE_BYTES) {
        await p.append_attachment(id, await blobToBase64(file.slice(offset, offset + PIECE_BYTES)));
        onProgress(Math.min(offset + PIECE_BYTES, file.size));
    }
    return p.finish_attachment(id);
}

export async function downloadAttachment(id: string): Promise<Blob> {
    const p = project();
    const parts: Uint8Array<ArrayBuffer>[] = [];
    let offset = 0;
    let mime = "application/octet-stream";
    for (;;) {
        const piece: { data: string; size: number; mime: string } = await p.read_attachment(id, offset, PIECE_BYTES);
        const bytes = base64ToBytes(piece.data);
        parts.push(bytes);
        mime = piece.mime || mime;
        offset += bytes.length;
        if (bytes.length === 0 || offset >= piece.size) break;
    }
    return new Blob(parts, { type: mime });
}

export async function fetchThumbnail(id: string): Promise<string> {
    const thumb: { data: string; mime: string } = await project().attachment_thumbnail(id, 480);
    return `data:${thumb.mime};base64,${thumb.data}`;
}
