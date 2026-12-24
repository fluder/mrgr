// Writes to the device clipboard; a hidden textarea + execCommand when the async API is missing or denied.
// False when neither worked.
export async function writeClipboard(text: string): Promise<boolean> {
    try {
        await navigator.clipboard.writeText(text);
        return true;
    } catch { /* fall through */ }
    const focused = document.activeElement as HTMLElement | null;
    const area = document.createElement("textarea");
    area.value = text;
    area.inputMode = "none";   // no native keyboard for the moment it has focus
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    let done = false;
    try { done = document.execCommand("copy"); } catch { /* nothing more to try */ }
    area.remove();
    focused?.focus({ preventScroll: true });
    return done;
}
