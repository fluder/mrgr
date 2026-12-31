import { isUnknownAgentCall } from "@/app_store/rpc_error";

// One finger on the stream as a finger on the remote page: its browser tells a tap, a scroll and a drag apart.

// A finger held still this long is a long press: on a text field or selected text it opens the edit menu.
export const LONG_PRESS_MS = 500;
export const LONG_PRESS_SLOP_PX = 8;

export type TouchSession = {
    touch_start?(x: number, y: number): Promise<unknown>;
    touch_move?(x: number, y: number): Promise<unknown>;
    touch_end?(): Promise<unknown>;
    touch_cancel?(): Promise<unknown>;
    hit_test?(x: number, y: number): Promise<{ is_text_field: boolean; is_on_selected_text: boolean }>;
    mouse_move(x: number, y: number): Promise<unknown>;
    mouse_button(button: number, pressed: boolean): Promise<unknown>;
    focus_editable?: boolean;
    has_selection?: boolean;
};

const supported = new WeakMap<TouchSession, boolean>();
const asked = new WeakSet<TouchSession>();

// Asked before the first touch, so that no gesture is lost on an agent without touch input.
export function probeTouch(session: TouchSession | null) {
    if (!session?.hit_test || asked.has(session)) return;
    asked.add(session);
    session.hit_test(0, 0).then(
        () => supported.set(session, true),
        (error) => { if (!isUnknownAgentCall(error, "hit_test")) asked.delete(session); },   // ask again later
    );
}

type Point = { x: number; y: number };

type Gesture = {
    session: TouchSession;
    pt: Point;
    clientX: number;
    clientY: number;
    moved: boolean;
    onSelection?: boolean;   // the long press is on selected text
    over: boolean;   // ended on the remote page; what is left of the local touch is ignored
    menu?: Promise<boolean>;   // set by the long press: whether it is one for the menu
    timer?: ReturnType<typeof setTimeout>;
};

const quiet = (call: Promise<unknown> | undefined) => { void call?.catch(() => {}); };

// start / move / end return true when the event is dealt with; on false the caller handles it itself.
export function createRealTouch(opts: {
    getSession: () => TouchSession | null;
    // Client to stream coordinates, null outside the picture.
    toPoint: (clientX: number, clientY: number) => Point | null;
    // Without a long press handler the touch is left to the caller.
    getLongPress: () => ((clientX: number, clientY: number) => void) | undefined;
    // The finger pans the local view (zoomed in): a moving finger is not for the remote page.
    isPanning?: () => boolean;
    onTap?: () => void;
    // A tap let go before the long press time, at its stream point. Called before the touch is ended on the remote page.
    onShortTap?: (pt: Point) => void;
}) {
    let gesture: Gesture | null = null;

    const finish = (g: Gesture, how: "end" | "cancel") => {
        if (g.over) return;
        g.over = true;
        clearTimeout(g.timer);
        quiet(how === "end" ? g.session.touch_end?.() : g.session.touch_cancel?.());
    };
    const openMenu = (g: Gesture) => {
        if (g.over) return;
        finish(g, "cancel");   // no click: it would clear the selection
        const { session, pt } = g;
        // A click as before focuses the field (Paste needs that); not where it would drop a selection.
        if (!g.onSelection && !(session.focus_editable && session.has_selection)) {
            quiet(session.mouse_move(pt.x, pt.y));
            quiet(session.mouse_button(0, true));
            quiet(session.mouse_button(0, false));
        }
        opts.getLongPress()?.(g.clientX, g.clientY);
    };
    const longPress = (g: Gesture) => {
        g.menu = g.session.hit_test!(g.pt.x, g.pt.y).then(
            (hit) => {
                g.onSelection = hit.is_on_selected_text;
                return hit.is_text_field || hit.is_on_selected_text;
            },
            () => false,
        );
        void g.menu.then((menu) => { if (menu) openMenu(g); });
    };
    const cancel = () => { if (gesture) finish(gesture, "cancel"); };
    const onVisibility = () => { if (document.hidden) cancel(); };
    document.addEventListener("visibilitychange", onVisibility);

    return {
        start(e: TouchEvent) {
            cancel();   // a second finger ends the first one's touch
            if (e.touches.length !== 1) return false;
            gesture = null;
            const session = opts.getSession();
            probeTouch(session);
            if (!session || !supported.get(session) || !opts.getLongPress()) return false;
            const { clientX, clientY } = e.touches[0];
            const pt = opts.toPoint(clientX, clientY);
            if (!pt) return false;
            const g: Gesture = { session, pt, clientX, clientY, moved: false, over: false };
            gesture = g;
            quiet(session.touch_start?.(pt.x, pt.y));
            g.timer = setTimeout(() => longPress(g), LONG_PRESS_MS);
            return true;
        },
        move(e: TouchEvent) {
            const g = gesture;
            if (!g) return false;
            if (e.touches.length !== 1) {   // a pinch
                cancel();
                return false;
            }
            if (g.over) return true;
            const { clientX, clientY } = e.touches[0];
            if (Math.abs(clientX - g.clientX) > LONG_PRESS_SLOP_PX || Math.abs(clientY - g.clientY) > LONG_PRESS_SLOP_PX) {
                g.moved = true;
                clearTimeout(g.timer);
            }
            if (opts.isPanning?.()) {
                if (!g.moved) return true;
                cancel();
                gesture = null;
                return false;
            }
            const pt = opts.toPoint(clientX, clientY);
            if (pt) quiet(g.session.touch_move?.(pt.x, pt.y));
            return true;
        },
        end(e: TouchEvent) {
            const g = gesture;
            if (!g) return false;
            if (e.touches.length === 0) gesture = null;
            clearTimeout(g.timer);
            if (g.over) return true;
            if (!g.moved) opts.onTap?.();
            if (!g.moved && !g.menu) opts.onShortTap?.(g.pt);
            // Lifted while the long press is still being looked at: the answer decides how the touch ends.
            if (g.menu && !g.moved) void g.menu.then((menu) => (menu ? openMenu(g) : finish(g, "end")));
            else finish(g, "end");
            return true;
        },
        cancel,
        dispose() {
            cancel();
            gesture = null;
            document.removeEventListener("visibilitychange", onVisibility);
        },
    };
}
