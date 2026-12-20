import { Icon } from "@/components/toolkit/Icon";
import React from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Dialog } from "@/components/toolkit/Dialog";
import { ImageZoomState, useImageZoom } from "@/components/toolkit/ImagePreview/zoom";
import { t } from "@/i18n";
import { formatSize } from "./files";
import { AttachmentData } from "./api";
import { AttachmentDraft, GalleryState, attachmentCache, openAttachment } from "./store";
import { downloadAttachment } from "./api";
import "./s.attachments.css";

// ── Prompt box: picking files ─────────────────────────────────────────────────────

// Paperclip button with a hidden file picker.
export const AttachButton = observer(function AttachButton(props: { draft: AttachmentDraft; disabled?: boolean }) {
    const input = React.useRef<HTMLInputElement>(null);
    return (
        <>
            <Clickable onClick={() => input.current?.click()}>
                <button className="attachments__add_btn" title={t("attach_add")} data-testid="attach-add"
                        disabled={props.disabled || props.draft.uploading}><Icon name="paperclip" /></button>
            </Clickable>
            <input ref={input} type="file" multiple hidden onChange={e => {
                if (e.target.files) props.draft.add(Array.from(e.target.files));
                e.target.value = "";  // picking the same file again fires onChange
            }} />
        </>
    );
});

// Paste and drag-and-drop of files onto a prompt box. Spread the handlers on its container and
// mark it as a drop target while `dragging`.
export function useFileDrop(draft: AttachmentDraft | null) {
    const [dragging, setDragging] = React.useState(false);
    const depth = React.useRef(0);  // dragenter/leave fire for every child element
    const hasFiles = (e: React.DragEvent) => !!draft && Array.from(e.dataTransfer.types).includes("Files");
    const handlers = {
        onPaste: (e: React.ClipboardEvent) => {
            // Text wins when the clipboard has both (e.g. spreadsheet cells come with an image).
            const files = Array.from(e.clipboardData.files);
            if (!draft || files.length === 0 || e.clipboardData.types.includes("text/plain")) return;
            e.preventDefault();
            draft.add(files);
        },
        onDragEnter: (e: React.DragEvent) => {
            if (!hasFiles(e)) return;
            e.preventDefault();
            depth.current++;
            setDragging(true);
        },
        onDragOver: (e: React.DragEvent) => {
            if (hasFiles(e)) e.preventDefault();
        },
        onDragLeave: (e: React.DragEvent) => {
            if (!hasFiles(e)) return;
            depth.current = Math.max(0, depth.current - 1);
            if (depth.current === 0) setDragging(false);
        },
        onDrop: (e: React.DragEvent) => {
            if (!hasFiles(e)) return;
            e.preventDefault();
            depth.current = 0;
            setDragging(false);
            draft!.add(Array.from(e.dataTransfer.files));
        },
    };
    return { dragging, handlers };
}

// Files waiting to be sent: thumbnail or icon, name, size, remove. Errors below.
export const DraftChips = observer(function DraftChips(props: { draft: AttachmentDraft }) {
    const { draft } = props;
    if (draft.isEmpty && !draft.error) return null;
    return (
        <div className="attachments__draft" data-testid="attach-draft">
            {draft.restored.map(a => (
                <div key={a.id} className="attachments__chip" title={a.name}>
                    <span className="attachments__chip_icon"><Icon name="file" /></span>
                    <span className="attachments__chip_name">{a.name}</span>
                    <span className="attachments__chip_size">{formatSize(a.size)}</span>
                    <Clickable onClick={() => draft.removeRestored(a.id)}>
                        <button className="attachments__chip_remove" title={t("attach_remove")} disabled={draft.uploading}>×</button>
                    </Clickable>
                </div>
            ))}
            {draft.files.map(f => (
                <div key={f.id} className="attachments__chip" title={f.name}>
                    {f.previewUrl
                        ? <img className="attachments__chip_thumb" src={f.previewUrl} alt="" />
                        : <span className="attachments__chip_icon"><Icon name="file" /></span>}
                    <span className="attachments__chip_name">{f.name}</span>
                    <span className="attachments__chip_size">
                        {draft.uploading ? `${Math.floor(100 * f.sent / Math.max(1, f.file.size))}%` : formatSize(f.file.size)}
                    </span>
                    <Clickable onClick={() => draft.remove(f.id)}>
                        <button className="attachments__chip_remove" title={t("attach_remove")} disabled={draft.uploading}>×</button>
                    </Clickable>
                </div>
            ))}
            {draft.error && <div className="attachments__error">{draft.error}</div>}
        </div>
    );
});

// ── Chat: sent files ──────────────────────────────────────────────────────────────

// Files of a sent message: images as thumbnails (click opens the full image), others as download links.
export const AttachmentList = observer(function AttachmentList(props: { items: AttachmentData[] }) {
    const [error, setError] = React.useState<string | null>(null);
    const images = props.items.filter(a => a.image);
    const files = props.items.filter(a => !a.image);
    const gallery = React.useRef<GalleryState>();
    gallery.current ??= new GalleryState(() => latest.current.length);
    const latest = React.useRef(images);
    latest.current = images;
    const [viewing, setViewing] = React.useState<AttachmentData | null>(null);
    if (props.items.length === 0) return null;
    const open = (a: AttachmentData, mode: "open" | "save") => {
        setError(null);
        openAttachment(a, mode).catch((e: any) => setError(e?.message ?? String(e)));
    };
    const g = gallery.current;
    const many = images.length >= 2;
    const current = many && g.index !== null ? images[g.index] ?? null : null;
    return (
        <div className="attachments__list" data-testid="attach-list">
            {images.length > 0 && (
                <div className={`attachments__images${many ? " attachments__images--row" : ""}`}>
                    {images.map((a, i) => {
                        const thumb = attachmentCache.thumbnail(a);
                        return (
                            <Clickable key={a.id} onClick={() => many ? g.open(i) : setViewing(a)}>
                                <button className={`attachments__image${many ? " attachments__image--small" : ""}`} title={`${a.name} · ${formatSize(a.size)}`}>
                                    {thumb ? <img className="attachments__image_img" src={thumb} alt={a.name} />
                                        : <span className="attachments__image_placeholder">{a.name}</span>}
                                </button>
                            </Clickable>
                        );
                    })}
                </div>
            )}
            {files.map(a => (
                <Clickable key={a.id} onClick={() => open(a, "save")}>
                    <button className="attachments__file" title={t("attach_download").replace("{name}", a.name)}>
                        <span className="attachments__chip_icon"><Icon name="file" /></span>
                        <span className="attachments__file_name">{a.name}</span>
                        <span className="attachments__chip_size">{formatSize(a.size)}</span>
                    </button>
                </Clickable>
            ))}
            {error && <div className="attachments__error">{error}</div>}
            {viewing && createPortal(<ImageViewer attachment={viewing} onClose={() => setViewing(null)} onAction={mode => open(viewing, mode)} />, document.body)}
            {current && createPortal(
                <ImageViewer attachment={current} onClose={() => g.close()} onAction={mode => open(current, mode)}
                             gallery={{ index: g.index!, count: images.length, onStep: d => g.step(d) }} />,
                document.body)}
        </div>
    );
});

// The full image in a dialog, mounted on body (a virtual-list row would clip it). Esc or a click outside closes;
// With `gallery` it is a carousel: prev/next buttons, ArrowLeft/ArrowRight, swipe, a counter.
export type GalleryProps = { index: number; count: number; onStep: (d: 1 | -1) => void };
const SWIPE_MIN_PX = 40;
// An image with a side of at least this many px (natural size) is "big": on a phone its modal fills the screen; smaller ones (icons) keep the small modal.
const BIG_IMAGE_PX = 400;

export const ImageViewer = observer(function ImageViewer(props: { attachment: AttachmentData; onClose: () => void; onAction: (mode: "open" | "save") => void; gallery?: GalleryProps }) {
    const { attachment: a, gallery } = props;
    const onStep = gallery?.onStep;
    const swipeFrom = React.useRef<number | null>(null);
    const stageRef = React.useRef<HTMLDivElement>(null);
    const imgRef = React.useRef<HTMLImageElement>(null);
    // The dialog is shown only once the image is loaded and its size class is known, so it opens at its final size.
    // On a carousel step the previous image stays (same dialog) until the next one is ready.
    const [shown, setShown] = React.useState<{ name: string; url: string; big: boolean } | null>(null);
    const [zoom] = React.useState(() => new ImageZoomState());
    const { handlers, transform, updateActualScale, pinched } = useImageZoom(zoom, {
        surfaceRef: stageRef, imgRef, active: !!shown,  // the stage mounts only once an image is shown
        ignore: ".attachments__viewer_nav",
    });
    React.useEffect(() => {
        if (!onStep) return;
        const onKey = (e: KeyboardEvent) => {
            if (e.key === "ArrowLeft") onStep(-1);
            else if (e.key === "ArrowRight") onStep(1);
        };
        window.addEventListener("keydown", onKey);
        return () => window.removeEventListener("keydown", onKey);
    }, [onStep]);
    const [error, setError] = React.useState<string | null>(null);
    React.useEffect(() => {
        let made: string | null = null;
        let gone = false;
        let probe: HTMLImageElement | null = null;
        setError(null);
        downloadAttachment(a.id)
            .then(blob => {
                if (gone) return;
                const url = made = URL.createObjectURL(blob);
                probe = new Image();
                probe.onload = () => {
                    if (gone) return;
                    made = null;  // now owned by `shown`
                    setShown({ name: a.name, url, big: Math.max(probe!.naturalWidth, probe!.naturalHeight) >= BIG_IMAGE_PX });
                };
                probe.onerror = () => { if (!gone) setError(t("image_error")); };
                probe.src = url;
            })
            .catch((e: any) => !gone && setError(e?.message ?? String(e)));
        return () => {
            gone = true;
            if (probe) { probe.onload = null; probe.onerror = null; }
            if (made) URL.revokeObjectURL(made);
        };
    }, [a.id, a.name]);
    // The shown url is released when replaced or on unmount.
    const shownUrl = shown?.url;
    React.useEffect(() => () => { if (shownUrl) URL.revokeObjectURL(shownUrl); }, [shownUrl]);
    React.useEffect(() => { zoom.resetZoom(); }, [zoom, shownUrl]);
    if (!shown && !error) return null;
    const big = shown?.big ?? false;
    const url = shown?.url ?? null;
    const title = (a.size ? `${a.name} · ${formatSize(a.size)}` : a.name) + (gallery ? ` · ${gallery.index + 1}/${gallery.count}` : "");
    return (
        <Dialog title={title} onClose={props.onClose} wide fillOnPhone={big}>
            <div ref={stageRef} className={`attachments__viewer_stage${zoom.zoomed ? " attachments__viewer_stage--zoomed" : ""}${big ? " attachments__viewer_stage--big" : ""}`}
                 {...handlers}
                 onPointerDown={e => { swipeFrom.current = e.clientX; handlers.onPointerDown(e); }}
                 onPointerCancel={e => { swipeFrom.current = null; handlers.onPointerCancel(e); }}
                 onPointerUp={e => {
                     const from = swipeFrom.current;
                     swipeFrom.current = null;
                     handlers.onPointerUp(e);
                     // A zoomed image is panned, not swiped; a pinch is not a swipe.
                     if (!onStep || from === null || zoom.zoomed || pinched.current) return;
                     const dx = e.clientX - from;
                     if (Math.abs(dx) >= SWIPE_MIN_PX) onStep(dx < 0 ? 1 : -1);
                 }}>
                {gallery && (
                    <Clickable onClick={() => gallery.onStep(-1)}>
                        <button className="attachments__viewer_nav attachments__viewer_nav--prev" title={t("attach_prev")} aria-label={t("attach_prev")}>‹</button>
                    </Clickable>
                )}
                {url ? <img ref={imgRef} className="attachments__viewer_img" src={url} alt={shown?.name} draggable={false}
                                 onLoad={() => updateActualScale()} style={{ transform }} />
                    : <div className="attachments__error">{error}</div>}
                {gallery && (
                    <Clickable onClick={() => gallery.onStep(1)}>
                        <button className="attachments__viewer_nav attachments__viewer_nav--next" title={t("attach_next")} aria-label={t("attach_next")}>›</button>
                    </Clickable>
                )}
            </div>
            <div className="attachments__viewer_actions">
                <Clickable onClick={() => props.onAction("open")}><button className="attachments__viewer_link">{t("attach_open_tab")}</button></Clickable>
                <Clickable onClick={() => props.onAction("save")}><button className="attachments__viewer_link">{t("attach_save")}</button></Clickable>
            </div>
        </Dialog>
    );
});

// An image of a Markdown text (`![name](attachment:<id>)`): thumbnail, click opens the full image.
export const AttachmentImage = observer(function AttachmentImage(props: { id: string; alt?: string }) {
    const [viewing, setViewing] = React.useState(false);
    const [error, setError] = React.useState<string | null>(null);
    const a: AttachmentData = { id: props.id, name: props.alt || "image", mime: "image/png", size: 0, image: true, path: "" };
    const thumb = attachmentCache.thumbnail(a);
    const failed = attachmentCache.failed.get(props.id);
    return (
        <>
            <Clickable onClick={() => setViewing(true)}>
                <button className="attachments__image attachments__inline_image" title={a.name}>
                    {thumb ? <img className="attachments__image_img" src={thumb} alt={a.name} />
                        : <span className="attachments__image_placeholder">{failed ?? a.name}</span>}
                </button>
            </Clickable>
            {error && <span className="attachments__error">{error}</span>}
            {viewing && createPortal(
                <ImageViewer attachment={a} onClose={() => setViewing(false)}
                             onAction={mode => { setError(null); openAttachment(a, mode).catch((e: any) => setError(e?.message ?? String(e))); }} />,
                document.body)}
        </>
    );
});
