// Stops rrweb following the text of a code editor while it re-lays out again and again (zoom),
// and records its present state once afterwards.
//
// The parts that hold the text are blocked by an attribute (not a class: the editor may rewrite
// those). rrweb only skips child changes of a blocked element: the recording and its node mirror
// keep the old children. So resuming moves each part out and back into its place, which rrweb
// records as a removal plus an add of the present subtree.

export const PAUSED_ATTRIBUTE = "data-rr-paused";
const EDITOR_TEXT_PARTS = ".view-lines, .view-overlays, .margin-view-overlays";

interface Mirror { removeNodeFromMap(node: Node): void }

/** Pauses the editors under `root`; returns the resume function. */
export function pauseEditorParts(root: Element, mirror: Mirror): () => void {
    const parts = Array.from(root.querySelectorAll(EDITOR_TEXT_PARTS), el => ({ el, before: Array.from(el.querySelectorAll("*")) }));
    parts.forEach(({ el }) => el.setAttribute(PAUSED_ATTRIBUTE, ""));
    return () => {
        for (const { el, before } of parts) {
            el.removeAttribute(PAUSED_ATTRIBUTE);
            // Removed while paused, unseen by rrweb: its mirror would keep them for good.
            for (const node of before) if (!node.isConnected) mirror.removeNodeFromMap(node);
            if (el.isConnected) el.parentNode!.insertBefore(el, el.nextSibling);
        }
    };
}
