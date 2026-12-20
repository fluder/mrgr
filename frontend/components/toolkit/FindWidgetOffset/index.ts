import { useCallback, useEffect, useState } from "react";

/** For a floating element placed inside an editor host (its offsetParent): the bottom edge
 *  (px from the host's top) of the open Monaco find widget, 0 when closed. Class-driven:
 *  observed from the host's DOM, no timers. Attach `ref` to the floating element and, when
 *  `bottom` is non-zero, move the element below that edge. */
export function useFindWidgetBottom(): { ref: (el: HTMLElement | null) => void; bottom: number; style?: React.CSSProperties } {
    const [el, setEl] = useState<HTMLElement | null>(null);
    const [bottom, setBottom] = useState(0);
    const ref = useCallback((node: HTMLElement | null) => setEl(node), []);
    useEffect(() => {
        // Observe the float's parent (always there); resolve the offsetParent at read time, since
        // it is null while the pane is not laid out (hidden / not yet displayed).
        const observed = el?.parentElement;
        if (!el || !observed) { setBottom(0); return; }
        const read = () => {
            const host = el.offsetParent;
            if (!host) { setBottom(0); return; }
            const w = host.querySelector(".monaco-editor .find-widget.visible") as HTMLElement | null;
            // layout box (offsetTop/Height), not getBoundingClientRect: Monaco slides the widget in with a transform.
            const ed = w?.closest(".monaco-editor") as HTMLElement | null;
            setBottom(w && ed ? Math.ceil(ed.getBoundingClientRect().top - host.getBoundingClientRect().top + w.offsetTop + w.offsetHeight) : 0);
        };
        read();
        const mo = new MutationObserver(read);
        mo.observe(observed, { subtree: true, childList: true, attributes: true, attributeFilter: ["class"] });
        return () => mo.disconnect();
    }, [el]);
    const style = bottom ? ({ "--find-bottom": bottom + "px" } as React.CSSProperties) : undefined;
    return { ref, bottom, style };
}
