import { useEffect } from "react";

// Where the top edge of the open on-screen keyboard is (viewport px), or null while none covers the page.
// The keyboard is a fixed overlay, so a list that fills the screen above it keeps its full height and its
// last rows sit behind the keyboard. A list calls useKeyboardOverlap on its container: the container gets
// the --vkb-overlap custom property (px the keyboard covers of it) and pads its bottom by it in CSS, so the
// list ends above the keyboard; the size change is what the list's own observers re-pin on.
let top: number | null = null;
const listeners = new Set<() => void>();

export function setKeyboardTop(value: number | null) {
    if (top === value) return;
    top = value;
    listeners.forEach(fn => fn());
}

export function useKeyboardOverlap(ref: React.RefObject<HTMLElement>) {
    const mounted = ref.current;  // the container may mount after the first render: the effect follows the element
    useEffect(() => {
        const el = ref.current;
        if (!el) return;
        const update = () => {
            const covered = top === null ? 0 : Math.max(0, Math.round(el.getBoundingClientRect().bottom - top));
            el.style.setProperty("--vkb-overlap", `${covered}px`);
        };
        update();
        listeners.add(update);
        window.addEventListener("resize", update);
        // The bottom of the container moves with the layout above or below it (composer growing).
        const ro = new ResizeObserver(update);
        ro.observe(el);
        return () => {
            listeners.delete(update);
            window.removeEventListener("resize", update);
            ro.disconnect();
            el.style.removeProperty("--vkb-overlap");
        };
    }, [mounted]);
}
