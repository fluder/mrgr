import { Icon } from "@/components/toolkit/Icon";
import React from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Dialog } from "@/components/toolkit/Dialog";
import { LoadingOverlay } from "@/components/LoadingOverlay";
import { ImageZoomState, useImageZoom } from "@/components/toolkit/ImagePreview/zoom";
import { t } from "@/i18n";
import { formatSize, standInUrl } from "./files";
import { AttachmentFile, CAP_BYTES, attachmentFiles } from "@/app_store/attachment_files";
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
                        <button className="attachments__chip_remove" title={t("attach_remove")} disabled={draft.uploading}><Icon name="x" line /></button>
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
                        <button className="attachments__chip_remove" title={t("attach_remove")} disabled={draft.uploading}><Icon name="x" line /></button>
                    </Clickable>
                </div>
            ))}
            {draft.error && <div className="attachments__error">{draft.error}</div>}
        </div>
    );
});

// ── Chat: sent files ──────────────────────────────────────────────────────────────

// The picture in a thumbnail box. The box cuts it to fill, but never enlarges it: its own size caps the <img>
// (a small one sits whole in the middle). Hidden until that size is known; the box itself has a fixed size.
function TileImage(props: { id: string; src: string; alt: string }) {
    const [style, setStyle] = React.useState<React.CSSProperties>({ visibility: "hidden" });
    return <img className="attachments__image_img" src={props.src} alt={props.alt} style={style}
                onLoad={e => { keepSize(props.id, e.currentTarget); setStyle({ maxWidth: e.currentTarget.naturalWidth, maxHeight: e.currentTarget.naturalHeight }); }}
                onError={() => setStyle({})} />;
}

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
                                    {thumb ? <TileImage key={thumb} id={a.id} src={thumb} alt={a.name} />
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
                        <span className="attachments__chip_size">{progress(attachmentFiles.get(a.id)) ?? formatSize(a.size)}</span>
                    </button>
                </Clickable>
            ))}
            {error && <div className="attachments__error">{error}</div>}
            {viewing && createPortal(<ImageViewer attachment={viewing} onClose={() => setViewing(null)} onAction={mode => open(viewing, mode)} />, document.body)}
            {current && createPortal(
                <ImageViewer attachment={current} onClose={() => g.close()} onAction={mode => open(current, mode)}
                             gallery={{ index: g.index!, count: images.length, onStep: d => g.step(d),
                                        around: [1, -1].map(d => images[(g.index! + d + images.length) % images.length]) }} />,
                document.body)}
        </div>
    );
});

function keepSize(id: string, img: HTMLImageElement) {
    attachmentCache.thumbnailSizes.set(id, { w: img.naturalWidth, h: img.naturalHeight });
}

// How far a download is; null when none runs.
function progress(file: AttachmentFile | undefined): string | null {
    if (!file || file.blob || file.error) return null;
    return file.total ? `${Math.floor(100 * file.received / file.total)}%` : "…";
}

// The full image in a dialog, mounted on body (a virtual-list row would clip it). Esc or a click outside closes;
// With `gallery` it is a carousel: prev/next buttons, ArrowLeft/ArrowRight, swipe, a counter.
export type GalleryProps = { index: number; count: number; onStep: (d: 1 | -1) => void; around: AttachmentData[] };
const SWIPE_MIN_PX = 40;
// An image with a side of at least this many px (natural size) is "big": its modal fills most of the screen; smaller ones (icons) keep the small modal.
// On a desktop a carousel always has the big modal, so it does not change size from image to image.
// A big image higher than wide is "tall": it is shown as wide as the modal allows and scrolled.
const BIG_IMAGE_PX = 400;

export const ImageViewer = observer(function ImageViewer(props: { attachment: AttachmentData; onClose: () => void; onAction: (mode: "open" | "save") => void; gallery?: GalleryProps }) {
    const { attachment: a, gallery } = props;
    const onStep = gallery?.onStep;
    const swipeFrom = React.useRef<number | null>(null);
    const stageRef = React.useRef<HTMLDivElement>(null);
    const imgRef = React.useRef<HTMLImageElement>(null);
    const scrollRef = React.useRef<HTMLDivElement>(null);
    // The dialog opens at once with a preloader; then the thumbnail, laid out as the full image, then that. Each is
    // decoded before it is shown, so on a carousel step the previous image stays until the next can be painted.
    const [shown, setShown] = React.useState<{ id: string; name: string; url: string | null; big: boolean; tall: boolean; full: boolean } | null>(null);
    const [zoom] = React.useState(() => new ImageZoomState());
    const { handlers, transform, updateActualScale, pinched, axis } = useImageZoom(zoom, {
        surfaceRef: stageRef, imgRef, scrollRef, fixedWhenFit: true, active: !!shown,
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
    const [held, setHeld] = React.useState<AttachmentFile | null>(null);
    React.useEffect(() => {
        setError(null);
        const file = attachmentFiles.hold(a.id, downloadAttachment);
        setHeld(file);
        return () => attachmentFiles.release(file);
    }, [a.id]);
    const file = held?.id === a.id ? held : null;
    const thumb = attachmentCache.thumbnail(a);
    const size = file?.size, fullUrl = file?.url, failed = file?.error;
    const isBig = (w: number, h: number) => Math.max(w, h) >= BIG_IMAGE_PX;
    const show = (url: string | null, w: number, h: number, full: boolean) => {
        const big = isBig(w, h);
        // The stand-in never replaces the full image, whichever is decoded first.
        setShown(prev => !full && prev?.id === a.id && prev.full ? prev : { id: a.id, name: a.name, url, big, tall: big && h > w, full });
    };
    // Whether the file was already downloaded when this image was opened or stepped to: then no preloader.
    const kept = React.useRef<{ id: string; yes: boolean }>();
    if (kept.current?.id !== a.id) kept.current = { id: a.id, yes: !!attachmentFiles.get(a.id)?.blob };
    const wasKept = kept.current.yes;
    React.useEffect(() => {
        // A kept image on a step goes straight from the previous one to the full one.
        if (!size || !thumb || (wasKept && shown)) return;
        let gone = false;
        const decoded = async (src: string) => { const img = new Image(); img.src = src; await img.decode(); return img; };
        decoded(thumb).then(async img => {
            const url = standInUrl(thumb, size, { w: img.naturalWidth, h: img.naturalHeight });
            if (!url) return;
            await decoded(url);
            if (!gone) show(url, size.w, size.h, false);
        }).catch(() => {});
        return () => { gone = true; };
    }, [a.id, size, thumb]);
    React.useEffect(() => {
        if (!fullUrl) return;
        let gone = false;
        const probe = new Image();
        probe.src = fullUrl;
        probe.decode().then(() => { if (!gone) show(fullUrl, probe.naturalWidth, probe.naturalHeight, true); })
            .catch(() => { if (!gone) { setShown(null); setError(t("image_error")); } });
        return () => { gone = true; };
    }, [fullUrl]);
    // Once the open image is there, the next and the previous one are loaded ahead, one after the other. Leaving
    // releases the one that runs, so it stops after its piece unless it is the image stepped to.
    const ready = shown?.id === a.id && shown.full;
    const around = gallery?.around;
    React.useEffect(() => {
        if (!ready || !around) return;
        let gone = false;
        let held: AttachmentFile | null = null;
        const drop = () => { if (held) attachmentFiles.release(held); held = null; };
        (async () => {
            let room = CAP_BYTES - a.size;
            for (const n of around) {
                if (n.size > room) continue;
                room -= n.size;
                held = attachmentFiles.hold(n.id, downloadAttachment);
                await held.done.catch(() => {});  // its error shows when it is opened
                if (gone) return;
                drop();
            }
        })();
        return () => { gone = true; drop(); };
    }, [a.id, ready, around?.map(n => n.id).join()]);
    React.useEffect(() => { if (failed) { setShown(null); setError(failed); } }, [failed]);
    const shownId = shown?.id;
    React.useEffect(() => { zoom.resetZoom(); }, [zoom, shownId]);
    // The next image of a carousel starts at its top.
    React.useLayoutEffect(() => { if (scrollRef.current) scrollRef.current.scrollTop = 0; }, [shownId]);
    // The size known before anything is shown; without one the modal is the big one, as for most images that
    // take time to load. A small image gets its room at once, so the modal does not change size.
    const known = attachmentFiles.get(a.id)?.size ?? attachmentCache.thumbnailSizes.get(a.id);
    const big = shown?.big ?? (!error && (!known || isBig(known.w, known.h)));
    const room = !shown && !error && !big && known
        ? `data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="${known.w}" height="${known.h}"/>`)}` : null;
    const url = shown?.url ?? null;
    const fillDesktop = big || !!gallery;
    const stageClass = ["attachments__viewer_stage", zoom.zoomed && "attachments__viewer_stage--zoomed", big && "attachments__viewer_stage--big",
        fillDesktop && "attachments__viewer_stage--fill", shown?.tall && "attachments__viewer_stage--tall", gallery && "attachments__viewer_stage--lanes"].filter(Boolean).join(" ");
    const title = (a.size ? `${a.name} · ${formatSize(a.size)}` : a.name) + (gallery ? ` · ${gallery.index + 1}/${gallery.count}` : "");
    return (
        <Dialog title={title} onClose={props.onClose} wide fillOnPhone={big} fillOnDesktop={fillDesktop}>
            <div ref={stageRef} className={stageClass}
                 {...handlers}
                 onPointerDown={e => { swipeFrom.current = e.clientX; handlers.onPointerDown(e); }}
                 onPointerCancel={e => { swipeFrom.current = null; handlers.onPointerCancel(e); }}
                 onPointerUp={e => {
                     const from = swipeFrom.current;
                     swipeFrom.current = null;
                     handlers.onPointerUp(e);
                     // A zoomed image is panned, not swiped; a pinch or a vertical drag is not a swipe.
                     if (!onStep || from === null || zoom.zoomed || pinched.current || axis.current === "y") return;
                     const dx = e.clientX - from;
                     if (Math.abs(dx) >= SWIPE_MIN_PX) onStep(dx < 0 ? 1 : -1);
                 }}>
                {gallery && (
                    <Clickable onClick={() => gallery.onStep(-1)}>
                        <button className="attachments__viewer_nav attachments__viewer_nav--prev" title={t("attach_prev")} aria-label={t("attach_prev")}><Icon name="chevron-left" line /></button>
                    </Clickable>
                )}
                {!error && !wasKept && shown?.id !== a.id && <LoadingOverlay />}
                {!error && !wasKept && !!file?.total && !(shown?.id === a.id && shown.full) && (
                    <div className="attachments__viewer_loading" role="status">{progress(file) ?? "…"}</div>
                )}
                {room && <img className="attachments__viewer_img attachments__viewer_room" src={room} alt="" />}
                {!error ? url && (
                    <div ref={scrollRef} className="attachments__viewer_scroll">
                        <div className="attachments__viewer_sheet">
                            <img ref={imgRef} className="attachments__viewer_img" src={url} alt={shown?.name} draggable={false} decoding="sync"
                                 onLoad={() => updateActualScale()} style={{ transform }} />
                        </div>
                    </div>
                ) : <div className="attachments__error">{error}</div>}
                {gallery && (
                    <Clickable onClick={() => gallery.onStep(1)}>
                        <button className="attachments__viewer_nav attachments__viewer_nav--next" title={t("attach_next")} aria-label={t("attach_next")}><Icon name="chevron-right" line /></button>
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
                    {thumb ? <TileImage key={thumb} id={a.id} src={thumb} alt={a.name} />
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
