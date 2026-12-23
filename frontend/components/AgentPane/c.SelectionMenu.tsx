import React from "react";
import { createPortal } from "react-dom";
import { t } from "@/i18n";
import { ContextMenu } from "@/components/toolkit/ContextMenu";
import { ContextMenuStore } from "@/components/toolkit/ContextMenu/store";

const GAP_PX = 28;     // below the selection: the touch selection handles hang right under its end
const MARGIN_PX = 8;
const DOT_GAP_PX = 4;  // the mouse dot sits right under the selection end

const FINE_POINTER = "(pointer: fine)";

// Whether the main pointer is precise (mouse), kept current when it changes.
function useFinePointer(): boolean {
    const [fine, setFine] = React.useState(() => window.matchMedia(FINE_POINTER).matches);
    React.useEffect(() => {
        const query = window.matchMedia(FINE_POINTER);
        const onChange = () => setFine(query.matches);
        query.addEventListener("change", onChange);
        return () => query.removeEventListener("change", onChange);
    }, []);
    return fine;
}

// Copy / Quote for the text selected inside `getRoot()`. With a mouse: a context menu opened by right click or by a small
// dot under the selection end. On touch: a floating menu right below the selection (the phone's own
// selection menu is above it), kept inside the screen. The buttons keep the selection when pressed.
export function SelectionMenu(props: { getRoot: () => HTMLElement | null; onQuote: (text: string) => void }) {
    const [state, setState] = React.useState<{ text: string; x: number; y: number } | null>(null);
    const ref = React.useRef<HTMLDivElement>(null);   // the pill, or the dot with a mouse
    const quote = React.useRef(props.onQuote);
    quote.current = props.onQuote;
    const fine = useFinePointer();
    const menuStore = React.useRef<ContextMenuStore>();
    if (!menuStore.current) menuStore.current = new ContextMenuStore();
    const options = React.useMemo(() => [
        { title: t("agent_selection_copy"), value: "copy" },
        { title: t("agent_selection_quote"), value: "quote" },
    ], []);
    // Runs Copy / Quote, then drops the selection and hides the menu at once; a new selection shows it again.
    const act = (value: string, text: string) => {
        if (value === "copy") navigator.clipboard.writeText(text).catch(() => {});
        else quote.current(text);
        document.getSelection()?.removeAllRanges();
        setState(null);
    };
    const openMenu = (x: number, y: number, text: string) => {
        menuStore.current!.show(x, y, options, (value) => act(value, text));
    };
    const stateRef = React.useRef(state);
    stateRef.current = state;

    // Right click on the selected text opens the menu (fine pointer only).
    React.useEffect(() => {
        if (!fine) return;
        const onContextMenu = (e: MouseEvent) => {
            const current = stateRef.current, root = props.getRoot();
            if (!current || !root || !(e.target instanceof Node) || !root.contains(e.target)) return;
            e.preventDefault();
            openMenu(e.clientX, e.clientY, current.text);
        };
        document.addEventListener("contextmenu", onContextMenu);
        return () => document.removeEventListener("contextmenu", onContextMenu);
    }, [fine]);

    React.useEffect(() => {
        const update = () => {
            const selection = document.getSelection();
            const root = props.getRoot();
            if (!selection || !root || selection.isCollapsed || selection.rangeCount === 0
                || !root.contains(selection.anchorNode) || !root.contains(selection.focusNode)) {
                setState(null);
                return;
            }
            const rects = selection.getRangeAt(0).getClientRects();
            const last = rects[rects.length - 1];
            const text = selection.toString();
            if (!last || !text) { setState(null); return; }
            setState({ text, x: last.right, y: last.bottom });
        };
        document.addEventListener("selectionchange", update);
        window.addEventListener("scroll", update, true);   // the timeline scrolls under the selection
        window.addEventListener("resize", update);
        const viewport = window.visualViewport;   // the keyboard and pinch zoom shrink it, not the window
        viewport?.addEventListener("resize", update);
        viewport?.addEventListener("scroll", update);
        return () => {
            document.removeEventListener("selectionchange", update);
            window.removeEventListener("scroll", update, true);
            window.removeEventListener("resize", update);
            viewport?.removeEventListener("resize", update);
            viewport?.removeEventListener("scroll", update);
        };
    }, []);

    // Placed once its size is known: centered on the selection end, inside the screen.
    React.useLayoutEffect(() => {
        const el = ref.current;
        if (!el || !state) return;
        const { width, height } = el.getBoundingClientRect();
        // Kept inside what is visible: the visual viewport (above the keyboard), in layout viewport coordinates.
        const view = window.visualViewport;
        const left = view?.offsetLeft ?? 0, top = view?.offsetTop ?? 0;
        const vw = view?.width ?? window.innerWidth, vh = view?.height ?? window.innerHeight;
        el.style.left = `${left + Math.max(MARGIN_PX, Math.min(state.x - left - width / 2, vw - width - MARGIN_PX))}px`;
        el.style.top = `${top + Math.max(MARGIN_PX, Math.min(state.y - top + (fine ? DOT_GAP_PX : GAP_PX), vh - height - MARGIN_PX))}px`;
    }, [state, fine]);

    if (fine) {
        return <>
            {state && createPortal(
                <button type="button" className="selection_menu__dot" ref={ref as any} data-testid="selection-dot"
                        aria-label={t("agent_selection_copy") + " / " + t("agent_selection_quote")}
                        onPointerDown={e => e.preventDefault()} onMouseDown={e => e.preventDefault()}
                        onClick={e => { const r = e.currentTarget.getBoundingClientRect(); openMenu(r.left, r.bottom, state.text); }} />,
                document.body)}
            <ContextMenu store={menuStore.current} options={options} />
        </>;
    }
    if (!state) return null;
    // pointerdown / mousedown default action moves focus and clears the selection: it is prevented, the click still comes
    const keep = { onPointerDown: (e: React.SyntheticEvent) => e.preventDefault(), onMouseDown: (e: React.SyntheticEvent) => e.preventDefault() };
    const text = state.text;
    return createPortal(
        <div className="selection_menu" ref={ref} data-testid="selection-menu">
            <button type="button" className="selection_menu__btn" {...keep}
                    onClick={() => act("copy", text)}>{t("agent_selection_copy")}</button>
            <button type="button" className="selection_menu__btn" {...keep}
                    onClick={() => act("quote", text)}>{t("agent_selection_quote")}</button>
        </div>,
        document.body,
    );
}
