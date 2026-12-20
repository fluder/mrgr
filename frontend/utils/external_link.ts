// True when href points outside the app (an absolute http(s) URL of another origin, or mailto:).
// Relative links, "#..." anchors and same-origin links are in-app navigation.
export function isExternalHref(href: string | undefined | null): boolean {
    if (!href) return false;
    const h = href.trim();
    if (h.startsWith("#")) return false;
    if (/^mailto:/i.test(h)) return true;
    if (!/^(https?:)?\/\//i.test(h)) return false;
    try {
        return new URL(h, window.location.href).origin !== window.location.origin;
    } catch {
        return false;
    }
}

// Attributes that make an anchor open in a new browser tab without navigating the app away.
export const NEW_TAB_ATTRS = { target: "_blank", rel: "noopener noreferrer" } as const;
