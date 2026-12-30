import { keyToKeysym } from "@/utils/keysym";

type InputSession = {
    mouse_button(button: number, pressed: boolean): Promise<unknown>;
    key(keysym: number, pressed: boolean): Promise<unknown>;
};

// Shift, Control, CapsLock, Meta, Alt.
const isModifier = (keysym: number) => keysym >= 0xFFE1 && keysym <= 0xFFEE;

// Forwards keys and mouse buttons and remembers what is held, so that every press gets its release:
// on key/button up, when `el` loses focus, when the page is hidden and on dispose.
export function forwardHeldInput(el: HTMLElement, getSession: () => InputSession | null) {
    // By physical key: the character of a key changes with Shift, the release must match the press.
    const keys = new Map<string, { keysym: number; release: () => void }>();
    const buttons = new Map<number, () => void>();

    const releaseKey = (id: string) => {
        const held = keys.get(id);
        keys.delete(id);
        held?.release();
    };
    const releaseButton = (button: number) => {
        const release = buttons.get(button);
        buttons.delete(button);
        release?.();
    };
    const releaseAll = () => {
        [...keys.keys()].forEach(releaseKey);
        [...buttons.keys()].forEach(releaseButton);
    };

    const onKeyDown = (e: KeyboardEvent) => {
        e.preventDefault();
        const keysym = keyToKeysym(e);
        const session = getSession();
        if (!keysym || !session) return;
        const id = e.code || e.key;
        // A repeat with another character (Shift pressed meanwhile) ends the earlier one first.
        if (keys.has(id) && keys.get(id)!.keysym !== keysym) releaseKey(id);
        keys.set(id, { keysym, release: () => void session.key(keysym, false) });
        void session.key(keysym, true);
    };
    const onKeyUp = (e: KeyboardEvent) => {
        e.preventDefault();
        releaseKey(e.code || e.key);
        // macOS sends no key up for a key pressed while Cmd is held: let those go with Cmd.
        if (e.key === "Meta") {
            [...keys].filter(([, held]) => !isModifier(held.keysym)).forEach(([id]) => releaseKey(id));
        }
    };
    const onMouseDown = (e: MouseEvent) => {
        el.focus();
        const session = getSession();
        if (!session) return;
        const button = e.button;
        buttons.set(button, () => void session.mouse_button(button, false));
        void session.mouse_button(button, true);
    };
    // On the window: a button dragged off the stream is let go outside of it.
    const onMouseUp = (e: MouseEvent) => releaseButton(e.button);
    const onVisibility = () => { if (document.hidden) releaseAll(); };

    el.addEventListener("keydown", onKeyDown);
    el.addEventListener("keyup", onKeyUp);
    el.addEventListener("mousedown", onMouseDown);
    el.addEventListener("blur", releaseAll);
    window.addEventListener("mouseup", onMouseUp);
    document.addEventListener("visibilitychange", onVisibility);

    return () => {
        releaseAll();
        el.removeEventListener("keydown", onKeyDown);
        el.removeEventListener("keyup", onKeyUp);
        el.removeEventListener("mousedown", onMouseDown);
        el.removeEventListener("blur", releaseAll);
        window.removeEventListener("mouseup", onMouseUp);
        document.removeEventListener("visibilitychange", onVisibility);
    };
}
