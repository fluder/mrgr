import React, { useEffect, useRef } from "react";
import { container } from "@/utils/mobx";
import { t } from "@/i18n";
import { SWIPE_GUARD_CLASS } from "@/utils/swipe";
import { ImagePreviewStore } from "./store";
import { useImageZoom } from "./zoom";
import "./s.image_preview.css";

export { isImagePath, imageMimeType, MAX_IMAGE_BYTES } from "./store";

export const ImagePreview = container((props: {
    store: ImagePreviewStore;
    path: string;
    loader: (() => Promise<any> | null) | null;
    version?: number;
}) => {
    const store = props.store;
    const surfaceRef = useRef<HTMLDivElement>(null);
    const imgRef = useRef<HTMLImageElement>(null);
    const zoom = store.zoom;
    const { handlers, transform, updateActualScale } = useImageZoom(zoom, {
        surfaceRef, imgRef, active: store.status === "ready", ignore: ".image_preview__controls",
    });

    useEffect(() => { void store.load(); }, [store, props.path, props.version, props.loader ? 1 : 0]);

    // New image: start fitted.
    useEffect(() => { zoom.resetZoom(); }, [zoom, props.path, props.version]);

    return (
        <div
            ref={surfaceRef}
            className={`image_preview ${SWIPE_GUARD_CLASS}${zoom.zoomed ? " image_preview--zoomed" : ""}`}
            {...handlers}
        >
            {store.status === "loading" && <div className="image_preview__spinner" />}
            {store.status === "ready" && (
                <img
                    ref={imgRef}
                    className="image_preview__img"
                    src={store.src}
                    alt={props.path.split("/").pop() ?? ""}
                    draggable={false}
                    onLoad={updateActualScale}
                    style={{ transform }}
                />
            )}
            {store.status === "ready" && (
                <div className="image_preview__controls">
                    <button type="button" className="image_preview__btn" title={t("image_zoom_actual")} onClick={() => { updateActualScale(); zoom.toggleActual(); }}>1:1</button>
                    <button type="button" className="image_preview__btn" title={t("image_zoom_fit")} disabled={!zoom.zoomed} onClick={() => zoom.resetZoom()}>Fit</button>
                </div>
            )}
            {store.status === "error" && (
                <div className="image_preview__message">{t("image_error")}{store.error ? ` ${store.error}` : ""}</div>
            )}
        </div>
    );
}, ImagePreviewStore);
