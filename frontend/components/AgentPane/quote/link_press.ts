// A long press on a link (or a task / file link) selects the whole link, like a long press selects a word, with the
// phone's own handles. The browser does not select the text of a real link (it opens its link menu or preview), so
// while the finger is down the link has no address: the long press sees plain text. A tap ends before its click, so
// the address is back when the click follows it.
const LINKS = ".markdown a[href], .markdown .markdown__task_link";
const PRESSED = "data-link-pressed";   // styled in s.quote.css

export function selectLinksByLongPress(getRoot: () => HTMLElement | null): () => void {
    let release: (() => void) | null = null;
    const onTouchStart = (e: TouchEvent) => {
        release?.();
        const root = getRoot();
        if (e.touches.length !== 1 || !(e.target instanceof Element) || !root?.contains(e.target)) return;
        const link = e.target.closest(LINKS);
        if (!link || !link.textContent) return;   // a linked picture keeps the browser's menu
        const href = link.getAttribute("href");
        link.setAttribute(PRESSED, "");
        link.removeAttribute("href");
        // On the link itself: the events stay with it even when it is redrawn out of the page.
        const end = () => {
            link.removeEventListener("touchend", end);
            link.removeEventListener("touchcancel", end);   // a scroll takes the touch
            link.removeAttribute(PRESSED);
            if (href !== null && !link.hasAttribute("href")) link.setAttribute("href", href);   // not over a new one of a redraw
            release = null;
        };
        link.addEventListener("touchend", end);
        link.addEventListener("touchcancel", end);
        release = end;
    };
    document.addEventListener("touchstart", onTouchStart, { capture: true, passive: true });
    return () => {
        release?.();
        document.removeEventListener("touchstart", onTouchStart, { capture: true });
    };
}
