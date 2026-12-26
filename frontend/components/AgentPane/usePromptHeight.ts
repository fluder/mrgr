import React, { useCallback, useEffect, useLayoutEffect, useRef } from "react";
import { appStore } from "@/app_store";


// Max height of the prompt field at 100% UI scale; above it the field scrolls.
const PROMPT_MAX_HEIGHT_PX = 200;

// The prompt textarea inside `areaRef` grows with its content. `value` is its current text. Returns the fit function,
// to be passed to TextInput's onValueRendered (the text reaches the DOM after the owner's own effects).
export function usePromptHeight(areaRef: React.RefObject<HTMLDivElement>, value: string): () => void {
    // Grow only when the content overflows the single-line height.
    const fit = useCallback(() => {
        const el = areaRef.current?.querySelector("textarea");
        if (!el) return;
        el.style.height = "";
        el.style.overflowY = "";
        const border = el.offsetHeight - el.clientHeight;
        const needed = el.scrollHeight + border;
        if (needed <= el.offsetHeight) return;
        const maxHeight = PROMPT_MAX_HEIGHT_PX * appStore.settings.fontFactor;
        el.style.height = `${Math.min(needed, maxHeight)}px`;
        el.style.overflowY = needed > maxHeight ? "auto" : "hidden";
    }, []);

    useLayoutEffect(fit, [value]);

    // Width changes (pane resize) change wrapping, so re-fit. The field comes and goes with the open tab.
    const observed = useRef<{ el: HTMLTextAreaElement; observer: ResizeObserver } | null>(null);
    useEffect(() => {
        const el = areaRef.current?.querySelector("textarea") ?? null;
        if (el === (observed.current?.el ?? null)) return;
        observed.current?.observer.disconnect();
        observed.current = null;
        if (!el) return;
        let width = el.clientWidth;
        const observer = new ResizeObserver(() => {
            if (el.clientWidth === width) return;
            width = el.clientWidth;
            fit();
        });
        observer.observe(el);
        observed.current = { el, observer };
    });
    useEffect(() => () => { observed.current?.observer.disconnect(); observed.current = null; }, []);

    return fit;
}
