// Prevent the browser's native virtual keyboard from appearing inside a container.
// Sets inputmode="none" on all textarea/input elements immediately and watches for new
// ones via MutationObserver. Returns a cleanup function that stops the observer.
export function suppressNativeMobileKeyboard(container: Element): () => void {
    const patch = () => {
        container.querySelectorAll<HTMLElement>('textarea, input').forEach(el => {
            el.setAttribute('inputmode', 'none');
        });
    };
    patch();
    const observer = new MutationObserver(patch);
    observer.observe(container, { childList: true, subtree: true });
    return () => observer.disconnect();
}
