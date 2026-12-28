import { useCallback, useEffect, useState } from "react";
import "./s.find_widget_offset.css";

/** For a floating element placed inside an editor host (its offsetParent): the bottom edge
 *  (px from the host's top) of the open Monaco find widget, 0 when closed. Event-driven,
 *  no timers, and idle while Find is closed: opening and closing arrive as `animationstart`
 *  (see the CSS), size changes of an open widget through a ResizeObserver. Attach `ref` to the floating element and, when
 *  `bottom` is non-zero, move the element below that edge. */
export function useFindWidgetBottom(): { ref: (el: HTMLElement | null) => void; bottom: number; style?: React.CSSProperties } {
    const [el, setEl] = useState<HTMLElement | null>(null);
    const [bottom, setBottom] = useState(0);
    const ref = useCallback((node: HTMLElement | null) => setEl(node), []);
    useEffect(() => {
        // Listen on the float's parent (always there); resolve the offsetParent at read time, since
        // it is null while the pane is not laid out (hidden / not yet displayed).
        const root = el?.parentElement;
        if (!el || !root) { setBottom(0); return; }
        // Filled only while a widget is open. Re-observing a target notifies again, so track them.
        const observed = new Set<Element>();
        const ro = new ResizeObserver(() => read());
        function read() {
            const w = root!.querySelector<HTMLElement>(".monaco-editor .find-widget.visible");
            const ed = w?.closest<HTMLElement>(".monaco-editor");
            if (!w || !ed) { ro.disconnect(); observed.clear(); setBottom(0); return; }
            // The widget for the Replace row, the editor for its removal or a move within the host.
            for (const target of [w, ed]) {
                if (!observed.has(target)) { observed.add(target); ro.observe(target); }
            }
            const host = el!.offsetParent;
            // layout box (offsetTop/Height), not getBoundingClientRect: Monaco slides the widget in with a transform.
            setBottom(host ? Math.ceil(ed.getBoundingClientRect().top - host.getBoundingClientRect().top + w.offsetTop + w.offsetHeight) : 0);
        }
        const onAnimation = (e: AnimationEvent) => {
            if (e.animationName.startsWith("find-widget-")) read();
        };
        read();
        root.addEventListener("animationstart", onAnimation);
        return () => {
            root.removeEventListener("animationstart", onAnimation);
            ro.disconnect();
        };
    }, [el]);
    const style = bottom ? ({ "--find-bottom": bottom + "px" } as React.CSSProperties) : undefined;
    return { ref, bottom, style };
}
