import React from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react-lite";
import { t } from "@/i18n";
import "@/components/AgentPane/s.quote_bar.css";   // the .selection_menu pill, shared with the agent pane

const MARGIN_PX = 8;
const KEY_CTRL = 0xFFE3, KEY_A = 0x61, KEY_C = 0x63;

// What the menu needs from the browser session.
export interface EditMenuSession {
    focus_editable: boolean;
    has_selection: boolean;
    key(keysym: number, pressed: boolean): Promise<unknown>;
    insert_text(text: string): Promise<unknown>;
    get_clipboard(): Promise<string>;
}

async function ctrlKey(session: EditMenuSession, keysym: number) {
    await session.key(KEY_CTRL, true);
    await session.key(keysym, true);
    await session.key(keysym, false);
    await session.key(KEY_CTRL, false);
}

// Writes to the phone clipboard; a hidden textarea + execCommand when the async API is missing or denied.
async function writeClipboard(text: string) {
    try {
        await navigator.clipboard.writeText(text);
        return;
    } catch { /* fall through */ }
    const area = document.createElement("textarea");
    area.value = text;
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    try { document.execCommand("copy"); } catch { /* nothing more to try */ }
    area.remove();
}

// Copy / Paste / Select all for the remote page, opened by a long touch at (x, y). Hides after a click and on any other tap.
export const EditMenu = observer(function EditMenu(props: {
    session: EditMenuSession | null;
    point: { x: number; y: number } | null;
    onClose: () => void;
    bottomLimit?: () => number;   // viewport y the menu must stay above (top of the on-screen keyboard)
    layoutKey?: number;           // changes when that limit moves, to re-place the open menu
}) {
    const { session, point, onClose, bottomLimit, layoutKey } = props;
    const ref = React.useRef<HTMLDivElement>(null);

    React.useEffect(() => {
        if (!point) return;
        const onOutside = (e: Event) => {
            if (e.target instanceof Node && ref.current?.contains(e.target)) return;
            onClose();
        };
        document.addEventListener("pointerdown", onOutside, true);
        document.addEventListener("touchstart", onOutside, true);
        return () => {
            document.removeEventListener("pointerdown", onOutside, true);
            document.removeEventListener("touchstart", onOutside, true);
        };
    }, [point, onClose]);

    React.useLayoutEffect(() => {
        const el = ref.current;
        if (!el || !point) return;
        const { width, height } = el.getBoundingClientRect();
        const view = window.visualViewport;
        const left = view?.offsetLeft ?? 0, top = view?.offsetTop ?? 0;
        const vw = view?.width ?? window.innerWidth;
        const vhFull = view?.height ?? window.innerHeight;
        const limit = bottomLimit?.();
        const vh = limit && limit > top ? Math.min(vhFull, limit - top) : vhFull;
        el.style.left = `${left + Math.max(MARGIN_PX, Math.min(point.x - left - width / 2, vw - width - MARGIN_PX))}px`;
        el.style.top = `${top + Math.max(MARGIN_PX, Math.min(point.y - top - height - MARGIN_PX, vh - height - MARGIN_PX))}px`;
    }, [point, bottomLimit, layoutKey, session?.focus_editable, session?.has_selection]);

    if (!point || !session) return null;

    const selectAll = () => { void ctrlKey(session, KEY_A); };
    const copy = async () => {
        await ctrlKey(session, KEY_C);
        const text = await session.get_clipboard();
        if (text) await writeClipboard(text);
    };
    const paste = async () => {
        let text = "";
        try { text = await navigator.clipboard.readText(); } catch { return; }   // unavailable or denied
        if (text) await session.insert_text(text);
    };
    const act = (run: () => unknown) => () => { onClose(); void run(); };
    // The buttons must not take focus from the stream.
    const keep = { onPointerDown: (e: React.SyntheticEvent) => e.preventDefault(), onMouseDown: (e: React.SyntheticEvent) => e.preventDefault() };

    return createPortal(
        <div className="selection_menu selection_menu--edit" ref={ref} data-testid="browser-edit-menu">
            {session.has_selection && (
                <button type="button" className="selection_menu__btn" {...keep} onClick={act(copy)}>{t("agent_selection_copy")}</button>
            )}
            {session.focus_editable && (
                <button type="button" className="selection_menu__btn" {...keep} onClick={act(paste)}>{t("browser_edit_paste")}</button>
            )}
            <button type="button" className="selection_menu__btn" {...keep} onClick={act(selectAll)}>{t("browser_edit_select_all")}</button>
        </div>,
        document.body,
    );
});
