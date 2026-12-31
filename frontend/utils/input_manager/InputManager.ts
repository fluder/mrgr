import type { AnyInputEvent, Binding, BindingCondition, GesturePhase, InputModifiers, Point } from './types';

const TAP_MAX_MOVE_PX = 8;
const TAP_MAX_VEL = 0.5;
const LONG_PRESS_MS = 500;
const FLING_REST_MS = 100;
const VELOCITY_ALPHA = 0.4;
const INERTIA_FRICTION = 0.97;
const INERTIA_MIN_VEL = 0.5;
// Inertia velocity and friction are defined per reference frame (60 fps); steps scale by real elapsed time.
const INERTIA_FRAME_MS = 1000 / 60;
// Longest step accepted; after a pause (tab switch, stall) the fling continues instead of jumping.
const INERTIA_MAX_DT_MS = 100;
// Fling start speed is measured over the touch moves of this last window before release.
const FLING_WINDOW_MS = 100;

// Touch fling tuning (user settings). The defaults are the constants above.
export const INERTIA_DEFAULTS = { friction: INERTIA_FRICTION, stopSpeed: INERTIA_MIN_VEL, windowMs: FLING_WINDOW_MS };
export type InertiaParams = typeof INERTIA_DEFAULTS;
let inertia: InertiaParams = { ...INERTIA_DEFAULTS };
export function setInertiaParams(p: InertiaParams) {
    inertia = p;
}

const MODAL_COMPONENTS = new Set(['dialog', 'settings-modal', 'agent-auth', 'setup-agent', 'team-settings']);

export class InputManager {
    // ── Raw event bus ────────────────────────────────────────────────────────
    private handlers = new Set<(e: AnyInputEvent) => boolean | 'native' | void>();

    // ── Action registry ──────────────────────────────────────────────────────
    private actions = new Map<string, { callback: () => void }[]>();

    // ── Binding table ────────────────────────────────────────────────────────
    private bindings: Binding[] = [];

    // ── Focus scope ──────────────────────────────────────────────────────────
    // Innermost marked element last clicked or focused. The focus stack is built from it when asked.
    private scopeElement: Element | null = null;
    private scopeResolver: (stack: string[]) => string[] = stack => stack;

    // ── Touch state ──────────────────────────────────────────────────────────
    private pickUpRows = new Map<HTMLElement, number>();  // rows with their own long press: last scroll time
    private touchPhase: 'idle' | 'scroll' | 'pinch' | 'long_press' = 'idle';
    private longPressTimer: number | null = null;
    // Pointer id that drives the current one-finger scroll (set when the touched element has touch-action none), null when the touch moves drive it.
    private scrollPointerId: number | null = null;
    private lastTouchPointerId: number | null = null;
    private lastTouchPointerDriven = false;
    private touchStartTarget: Element | null = null;
    private touchStartX = 0;
    private touchStartY = 0;
    private touchLastX = 0;
    private touchLastY = 0;
    private touchVelX = 0;
    private touchVelY = 0;
    private touchSamples: { t: number; x: number; y: number }[] = [];
    private pinchStartDist = 0;
    private pinchLastScale = 1;

    // ── Scroll inertia state ─────────────────────────────────────────────────
    private scrollInertiaRafId: number | null = null;
    private scrollInertiaVelX = 0;
    private scrollInertiaVelY = 0;
    private scrollInertiaSource: 'touch' | 'touchpad' = 'touch';
    private scrollInertiaTarget: Element | null = null;
    private scrollInertiaLastX = 0;
    private scrollInertiaLastY = 0;
    private scrollInertiaLastTime = 0;

    // ── Current DOM event (set during synchronous dispatch, for preventDefault) ─
    private currentDomEvent: Event | null = null;

    // ── Mouse drag state ─────────────────────────────────────────────────────
    private dragActive = false;
    private dragButton = 0;
    private dragStartTarget: Element | null = null;
    private dragLastX = 0;
    private dragLastY = 0;

    // ── Public API ───────────────────────────────────────────────────────────

    registerAction(componentName: string, actionName: string, callback: () => void): () => void {
        // The same action may be registered twice (a dialog on top of a dialog): the newest one runs,
        // and the older one is back when it goes.
        const id = `${componentName}:${actionName}`;
        const entry = { callback };
        this.actions.set(id, [...(this.actions.get(id) ?? []), entry]);
        return () => {
            const left = (this.actions.get(id) ?? []).filter(e => e !== entry);
            if (left.length) this.actions.set(id, left);
            else this.actions.delete(id);
        };
    }

    setBindings(bindings: Binding[]): void {
        this.bindings = bindings;
    }

    // Native panning would take a claimed long press away from its handler (touchcancel): an element on which a long press drags registers here.
    blockPanDuringLongPress(el: HTMLElement): () => void {
        const onTouchMove = (e: TouchEvent) => { if (this.touchPhase === 'long_press' && e.cancelable) e.preventDefault(); };
        const onScroll = () => { this.pickUpRows.set(el, performance.now()); };
        this.pickUpRows.set(el, -Infinity);
        el.addEventListener('touchmove', onTouchMove, { passive: false });
        el.addEventListener('scroll', onScroll, { passive: true });
        return () => {
            this.pickUpRows.delete(el);
            el.removeEventListener('touchmove', onTouchMove);
            el.removeEventListener('scroll', onScroll);
        };
    }

    // The inertia tracked here runs on after a natively scrolled row has come to rest (at its end, say), so for a row
    // with a long press of its own only the row's scroll events tell whether a touch stops a fling.
    private stopsFling(target: EventTarget | null): boolean {
        for (const [row, scrolledAt] of this.pickUpRows) {
            if (target instanceof Node && row.contains(target)) return performance.now() - scrolledAt < FLING_REST_MS;
        }
        return this.scrollInertiaRafId !== null;
    }

    // Lets the app replace a stack that names nothing or something no longer on screen.
    setScopeResolver(resolver: (stack: string[]) => string[]): void {
        this.scopeResolver = resolver;
    }

    subscribe(handler: (e: AnyInputEvent) => boolean | 'native' | void): () => void {
        this.handlers.add(handler);
        return () => this.handlers.delete(handler);
    }

    // Attach all listeners to the document. Returns a cleanup function.
    attach(): () => void {
        document.addEventListener('keydown', this.onKeyDown);
        document.addEventListener('keydown', this.onKeyDownCapture, { capture: true });
        // capture: true to see wheel events before Monaco's internal stopPropagation
        document.addEventListener('wheel', this.onWheel, { capture: true, passive: false });
        document.addEventListener('touchstart', this.onTouchStart, { passive: true });
        document.addEventListener('touchmove', this.onTouchMove, { passive: true });
        document.addEventListener('touchend', this.onTouchEnd, { passive: false });
        document.addEventListener('touchcancel', this.onTouchCancel, { passive: true });
        document.addEventListener('mousedown', this.onMouseDown);
        document.addEventListener('mousemove', this.onMouseMove);
        document.addEventListener('mouseup', this.onMouseUp);
        document.addEventListener('pointerdown', this.onPointerDown);
        document.addEventListener('pointermove', this.onPointerMove);
        document.addEventListener('focusin', this.onFocusIn);

        const observer = new MutationObserver(mutations => {
            for (const mutation of mutations) {
                for (const node of mutation.addedNodes) {
                    if (!(node instanceof Element)) continue;
                    if (node.getAttribute('data-input-focus') === 'move') {
                        this.updateFocusStack(node);
                    }
                    for (const child of node.querySelectorAll('[data-input-focus="move"]')) {
                        this.updateFocusStack(child);
                    }
                }
            }
        });
        observer.observe(document.body, { childList: true, subtree: true });

        return () => {
            document.removeEventListener('keydown', this.onKeyDown);
            document.removeEventListener('keydown', this.onKeyDownCapture, { capture: true });
            document.removeEventListener('wheel', this.onWheel, { capture: true });
            document.removeEventListener('touchstart', this.onTouchStart);
            document.removeEventListener('touchmove', this.onTouchMove);
            document.removeEventListener('touchend', this.onTouchEnd);
            document.removeEventListener('touchcancel', this.onTouchCancel);
            document.removeEventListener('mousedown', this.onMouseDown);
            document.removeEventListener('mousemove', this.onMouseMove);
            document.removeEventListener('mouseup', this.onMouseUp);
            document.removeEventListener('pointerdown', this.onPointerDown);
            document.removeEventListener('pointermove', this.onPointerMove);
            document.removeEventListener('focusin', this.onFocusIn);
            observer.disconnect();
            this.stopScrollInertia();
            this.stopLongPressTimer();
        };
    }

    // ── Focus stack ──────────────────────────────────────────────────────────

    private rebuildStackFromElement(el: Element | null): string[] {
        const stack: string[] = [];
        let node: Element | null = el;
        while (node) {
            const name = node.getAttribute('data-input-component');
            if (name) stack.unshift(name);
            node = node.parentElement;
        }
        return stack;
    }

    private updateFocusStack(el: Element | null): void {
        const marked = el?.closest('[data-input-component]');
        if (marked) this.scopeElement = marked;
        // keep last known if there is no marked ancestor
    }

    private focusStack(): string[] {
        // Once the element is gone or hidden, a dialog that is still open takes the keys.
        const shown = (node: Element) => node.isConnected && node.getClientRects().length > 0;
        const el = this.scopeElement && shown(this.scopeElement)
            ? this.scopeElement
            : Array.from(document.querySelectorAll('[data-input-focus="move"]')).filter(shown).pop() ?? null;
        const stack = this.scopeResolver(this.rebuildStackFromElement(el));
        // A modal cuts off the component it sits in: its keys must not act behind it.
        const modal = stack.findLastIndex(name => MODAL_COMPONENTS.has(name));
        return modal > 0 ? stack.slice(modal) : stack;
    }

    // ── Binding dispatch ─────────────────────────────────────────────────────

    private runAction(id: string): void {
        this.actions.get(id)?.at(-1)?.callback();
    }

    private matchesCondition(cond: BindingCondition, event: AnyInputEvent): boolean {
        if (cond.eventType !== event.type) return false;
        if (cond.chord) {
            if (event.type !== 'key' || event.chord !== cond.chord) return false;
        }
        return true;
    }

    private dispatchToBindings(event: AnyInputEvent, stack: string[], capture = false): boolean {
        // A capture or component binding counts only while its action is registered, so the key stays with the page otherwise.
        const bindings = this.bindings.filter(b => !!b.capture === capture
            && ((!capture && !b.condition.focusedComponent) || this.actions.has(b.actionId)));
        // Walk top (innermost) to bottom (outermost) — first level with a match wins,
        // but all bindings at that level fire (supports multiple actions per key).
        for (let i = stack.length - 1; i >= 0; i--) {
            const matched = bindings.filter(
                b => b.condition.focusedComponent === stack[i] && this.matchesCondition(b.condition, event)
            );
            if (matched.length > 0) {
                matched.forEach(b => this.runAction(b.actionId));
                return true;
            }
        }
        // With a modal open, any other app hotkey is consumed and does nothing, so the browser does not get it either.
        if (!capture && stack.some(name => MODAL_COMPONENTS.has(name))) {
            return this.bindings.some(b => !b.capture && this.matchesCondition(b.condition, event));
        }
        // Fall back to global bindings — all matching globals fire.
        const globals = bindings.filter(b => !b.condition.focusedComponent && this.matchesCondition(b.condition, event));
        if (globals.length > 0) {
            globals.forEach(b => this.runAction(b.actionId));
            return true;
        }
        return false;
    }

    private emit(event: AnyInputEvent): boolean {
        let claimed = false;
        let native = false;
        this.handlers.forEach(h => {
            const claim = h(event);
            if (claim === true) claimed = true;
            else if (claim === 'native') native = true;
        });
        // 'native' hides the event from the page's own handlers and leaves the browser's default action.
        if ((claimed || native) && this.currentDomEvent) {
            if (claimed) this.currentDomEvent.preventDefault();
            this.currentDomEvent.stopImmediatePropagation();
        }
        return claimed;
    }

    // ── Long press ───────────────────────────────────────────────────────────

    private emitLongPress(phase: GesturePhase): boolean {
        return this.emit({
            type: 'long_press',
            phase,
            position: { x: this.touchLastX, y: this.touchLastY },
            startTarget: this.touchStartTarget,
        });
    }

    private longPressMove(x: number, y: number): void {
        this.touchLastX = x;
        this.touchLastY = y;
        this.emitLongPress('change');
    }

    private fireLongPress = (): void => {
        this.longPressTimer = null;
        if (this.touchPhase !== 'scroll' || !this.emitLongPress('start')) return;
        // The touch is taken over: close its scroll gesture.
        this.emit({
            type: 'scroll',
            dx: 0, dy: 0,
            velocityX: 0, velocityY: 0,
            phase: 'end',
            position: { x: this.touchLastX, y: this.touchLastY },
            startTarget: this.touchStartTarget,
            source: 'touch',
        });
        this.touchPhase = 'long_press';
    };

    // ── Scroll inertia ───────────────────────────────────────────────────────

    private startScrollInertia(velX: number, velY: number, source: 'touch' | 'touchpad', target: Element | null, lastX: number, lastY: number): void {
        this.stopScrollInertia();
        this.scrollInertiaVelX = velX;
        this.scrollInertiaVelY = velY;
        this.scrollInertiaSource = source;
        this.scrollInertiaTarget = target;
        this.scrollInertiaLastX = lastX;
        this.scrollInertiaLastY = lastY;
        this.scrollInertiaLastTime = performance.now();
        this.scrollInertiaRafId = requestAnimationFrame(this.scrollInertiaStep);
    }

    private stopScrollInertia(): void {
        if (this.scrollInertiaRafId !== null) {
            cancelAnimationFrame(this.scrollInertiaRafId);
            this.scrollInertiaRafId = null;
        }
    }

    private stopLongPressTimer(): void {
        if (this.longPressTimer !== null) {
            clearTimeout(this.longPressTimer);
            this.longPressTimer = null;
        }
    }

    private scrollInertiaStep = (now: number): void => {
        const dt = Math.min(Math.max(now - this.scrollInertiaLastTime, 0), INERTIA_MAX_DT_MS);
        this.scrollInertiaLastTime = now;
        const frames = dt / INERTIA_FRAME_MS;
        const friction = Math.pow(inertia.friction, frames);
        this.scrollInertiaVelX *= friction;
        this.scrollInertiaVelY *= friction;
        if (Math.abs(this.scrollInertiaVelX) < inertia.stopSpeed && Math.abs(this.scrollInertiaVelY) < inertia.stopSpeed) {
            this.scrollInertiaRafId = null;
            return;
        }
        this.emit({
            type: 'scroll',
            dx: this.scrollInertiaVelX * frames,
            dy: this.scrollInertiaVelY * frames,
            velocityX: this.scrollInertiaVelX,
            velocityY: this.scrollInertiaVelY,
            phase: 'change',
            position: { x: this.scrollInertiaLastX, y: this.scrollInertiaLastY },
            startTarget: this.scrollInertiaTarget,
            source: this.scrollInertiaSource,
            inertia: true,
        });
        this.scrollInertiaRafId = requestAnimationFrame(this.scrollInertiaStep);
    };

    // One finger scroll movement, from pointer events or (elements without touch-action none) touch events.
    private scrollMove(x: number, y: number, ts: number): void {
        if (Math.abs(x - this.touchStartX) >= TAP_MAX_MOVE_PX || Math.abs(y - this.touchStartY) >= TAP_MAX_MOVE_PX) this.stopLongPressTimer();
        const dx = this.touchLastX - x;
        const dy = this.touchLastY - y;
        this.touchVelX = this.touchVelX * (1 - VELOCITY_ALPHA) + dx * VELOCITY_ALPHA;
        this.touchVelY = this.touchVelY * (1 - VELOCITY_ALPHA) + dy * VELOCITY_ALPHA;
        this.touchLastX = x;
        this.touchLastY = y;
        const samples = this.touchSamples;
        samples.push({ t: ts, x, y });
        while (samples.length > 2 && samples[1].t <= ts - inertia.windowMs) samples.shift();
        const event: AnyInputEvent = {
            type: 'scroll',
            dx, dy,
            velocityX: this.touchVelX,
            velocityY: this.touchVelY,
            phase: 'change',
            position: { x, y },
            startTarget: this.touchStartTarget,
            source: 'touch',
        };
        this.emit(event);
        const localStack = this.rebuildStackFromElement(this.touchStartTarget);
        this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
    }

    // Release speed from timestamps, in px per reference frame: displacement from the last sample at or
    // before the window start to the last sample, divided by the time up to release. A finger held still
    // before release therefore gives (almost) no fling, independent of how many touch events arrived.
    private flingVelocity(endTime: number): { x: number; y: number } {
        const samples = this.touchSamples;
        if (samples.length < 2) return { x: 0, y: 0 };
        const last = samples[samples.length - 1];
        const windowStart = endTime - inertia.windowMs;
        let base = samples[0];
        for (const s of samples) {
            if (s.t <= windowStart) base = s;
            else break;
        }
        const dt = Math.max(endTime - base.t, 1);
        return {
            x: ((base.x - last.x) / dt) * INERTIA_FRAME_MS,
            y: ((base.y - last.y) / dt) * INERTIA_FRAME_MS,
        };
    }

    // ── Helpers ──────────────────────────────────────────────────────────────

    // Touchpad events use pixel mode with small continuous deltas.
    // A physical mouse wheel click produces large discrete deltas or non-pixel deltaMode.
    private isTouchpadEvent(e: WheelEvent): boolean {
        if (e.deltaMode !== 0) return false;
        if (Math.abs(e.deltaY) >= 50 && Math.abs(e.deltaX) < 1) return false;
        return true;
    }

    private wheelDeltaToPx(delta: number, deltaMode: number): number {
        if (deltaMode === 1 /* DOM_DELTA_LINE */) return delta * 20;
        if (deltaMode === 2 /* DOM_DELTA_PAGE */) return delta * window.innerHeight;
        return delta;
    }

    private modifiers(e: MouseEvent | KeyboardEvent | WheelEvent): InputModifiers {
        return { ctrl: e.ctrlKey, meta: e.metaKey, shift: e.shiftKey, alt: e.altKey };
    }

    private pinchDist(touches: TouchList): number {
        const dx = touches[0].clientX - touches[1].clientX;
        const dy = touches[0].clientY - touches[1].clientY;
        return Math.sqrt(dx * dx + dy * dy);
    }

    private pinchCenter(touches: TouchList): Point {
        return {
            x: (touches[0].clientX + touches[1].clientX) / 2,
            y: (touches[0].clientY + touches[1].clientY) / 2,
        };
    }

    private buildChord(e: KeyboardEvent): string {
        const parts: string[] = [];
        if (e.ctrlKey) parts.push('ctrl');
        if (e.metaKey) parts.push('meta');
        if (e.shiftKey) parts.push('shift');
        if (e.altKey) parts.push('alt');
        const key = /^Key[A-Z]$/.test(e.code) ? e.code.slice(3).toLowerCase()
                  : /^Digit[0-9]$/.test(e.code) ? e.code.slice(5)
                  : e.key.toLowerCase();
        parts.push(key);
        return parts.join('+');
    }

    // ── Focus listeners ──────────────────────────────────────────────────────

    private onPointerDown = (e: PointerEvent) => {
        // Touch focus is handled exclusively in onTouchEnd (tap detection).
        // Allowing touch here would shift keyboard focus on every scroll start.
        if (e.pointerType === 'touch') {
            // The browser withholds touchmove inside its touch slop but still delivers pointermove from the first pixel, so a touch on an element with touch-action none (no native panning, no pointercancel) is scrolled from pointer events.
            if (e.isPrimary) {
                this.lastTouchPointerId = e.pointerId;
                this.lastTouchPointerDriven = e.target instanceof Element && getComputedStyle(e.target).touchAction === 'none';
            }
            return;
        }
        this.updateFocusStack(e.target instanceof Element ? e.target : null);
    };

    private onPointerMove = (e: PointerEvent) => {
        if (e.pointerType !== 'touch' || e.pointerId !== this.scrollPointerId) return;
        if (this.touchPhase === 'scroll') this.scrollMove(e.clientX, e.clientY, e.timeStamp);
        else if (this.touchPhase === 'long_press') this.longPressMove(e.clientX, e.clientY);
    };

    private onFocusIn = (e: FocusEvent) => {
        // covers tab navigation and programmatic .focus() calls
        this.updateFocusStack(e.target instanceof Element ? e.target : null);
    };

    // ── Input event handlers ─────────────────────────────────────────────────

    private onKeyDown = (e: KeyboardEvent) => {
        if (['Control', 'Meta', 'Shift', 'Alt'].includes(e.key)) return;
        const event: AnyInputEvent = {
            type: 'key',
            chord: this.buildChord(e),
            modifiers: this.modifiers(e),
            originalEvent: e,
        };
        this.emit(event);
        if (this.dispatchToBindings(event, this.focusStack())) e.preventDefault();
    };

    // Capture-phase bindings run before the focused element (a code editor binds some of the same keys) and consume the key.
    private onKeyDownCapture = (e: KeyboardEvent) => {
        if (['Control', 'Meta', 'Shift', 'Alt'].includes(e.key)) return;
        if (!this.bindings.some(b => b.capture)) return;
        const event: AnyInputEvent = { type: 'key', chord: this.buildChord(e), modifiers: this.modifiers(e), originalEvent: e };
        if (this.dispatchToBindings(event, this.focusStack(), true)) {
            e.preventDefault();
            e.stopPropagation();
        }
    };

    private onWheel = (e: WheelEvent) => {
        const target = e.target instanceof Element ? e.target : null;
        this.currentDomEvent = e;
        if (e.ctrlKey) {
            e.preventDefault();
            const event: AnyInputEvent = {
                type: 'ctrl_wheel',
                deltaY: e.deltaY,
                position: { x: e.clientX, y: e.clientY },
                startTarget: target,
                originalEvent: e,
            };
            this.emit(event);
            const localStack = this.rebuildStackFromElement(target);
            this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
        } else {
            const dx = this.wheelDeltaToPx(e.deltaX, e.deltaMode);
            const dy = this.wheelDeltaToPx(e.deltaY, e.deltaMode);
            const isTouchpad = this.isTouchpadEvent(e);
            if (isTouchpad) {
                this.stopScrollInertia();
            }
            const event: AnyInputEvent = {
                type: 'scroll',
                dx, dy,
                velocityX: dx,
                velocityY: dy,
                phase: 'change',
                position: { x: e.clientX, y: e.clientY },
                startTarget: target,
                source: isTouchpad ? 'touchpad' : 'wheel',
                modifiers: this.modifiers(e),
            };
            this.emit(event);
        }
        this.currentDomEvent = null;
    };

    private onTouchStart = (e: TouchEvent) => {
        this.stopLongPressTimer();
        if (e.touches.length === 1) {
            // A touch that stops a running fling is not a long press.
            const stopsFling = this.stopsFling(e.target);
            this.stopScrollInertia();
            const t = e.changedTouches[0];
            this.touchPhase = 'scroll';
            this.scrollPointerId = this.lastTouchPointerDriven ? this.lastTouchPointerId : null;
            this.touchStartTarget = t.target instanceof Element ? t.target : null;
            this.touchStartX = this.touchLastX = t.clientX;
            this.touchStartY = this.touchLastY = t.clientY;
            this.touchVelX = 0;
            this.touchVelY = 0;
            this.touchSamples = [{ t: e.timeStamp, x: t.clientX, y: t.clientY }];
            const event: AnyInputEvent = {
                type: 'scroll',
                dx: 0, dy: 0,
                velocityX: 0, velocityY: 0,
                phase: 'start',
                position: { x: t.clientX, y: t.clientY },
                startTarget: this.touchStartTarget,
                source: 'touch',
            };
            this.emit(event);
            const localStack = this.rebuildStackFromElement(this.touchStartTarget);
            this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
            if (!stopsFling) this.longPressTimer = window.setTimeout(this.fireLongPress, LONG_PRESS_MS);
        } else if (e.touches.length === 2) {
            this.scrollPointerId = null;
            if (this.touchPhase === 'long_press') this.emitLongPress('end');
            if (this.touchPhase === 'scroll') {
                this.stopScrollInertia();
                this.emit({
                    type: 'scroll',
                    dx: 0, dy: 0,
                    velocityX: 0, velocityY: 0,
                    phase: 'cancel',
                    position: { x: this.touchLastX, y: this.touchLastY },
                    startTarget: this.touchStartTarget,
                    source: 'touch',
                });
            }
            this.touchPhase = 'pinch';
            this.pinchStartDist = this.pinchDist(e.touches);
            this.pinchLastScale = 1;
            const event: AnyInputEvent = {
                type: 'pinch',
                scale: 1,
                scaleDelta: 0,
                center: this.pinchCenter(e.touches),
                phase: 'start',
                startTarget: this.touchStartTarget,
            };
            this.emit(event);
            const localStack = this.rebuildStackFromElement(this.touchStartTarget);
            this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
        }
    };

    private onTouchMove = (e: TouchEvent) => {
        if (e.touches.length === 1 && this.touchPhase === 'long_press') {
            if (this.scrollPointerId === null) this.longPressMove(e.touches[0].clientX, e.touches[0].clientY);
        } else if (e.touches.length === 1 && this.touchPhase === 'scroll') {
            if (this.scrollPointerId === null) this.scrollMove(e.touches[0].clientX, e.touches[0].clientY, e.timeStamp);
        } else if (e.touches.length === 2 && this.touchPhase === 'pinch') {
            const dist = this.pinchDist(e.touches);
            const scale = dist / this.pinchStartDist;
            const scaleDelta = scale - this.pinchLastScale;
            this.pinchLastScale = scale;
            const event: AnyInputEvent = {
                type: 'pinch',
                scale,
                scaleDelta,
                center: this.pinchCenter(e.touches),
                phase: 'change',
                startTarget: this.touchStartTarget,
            };
            this.emit(event);
            const localStack = this.rebuildStackFromElement(this.touchStartTarget);
            this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
        }
    };

    private onTouchEnd = (e: TouchEvent) => {
        this.stopLongPressTimer();
        if (e.touches.length === 0) this.scrollPointerId = null;
        if (this.touchPhase === 'long_press' && e.touches.length === 0) {
            if (e.cancelable) e.preventDefault();   // no click for the held finger
            this.emitLongPress('end');
            this.touchPhase = 'idle';
        } else if (this.touchPhase === 'scroll' && e.touches.length === 0) {
            const isTap =
                Math.abs(this.touchVelX) < TAP_MAX_VEL &&
                Math.abs(this.touchVelY) < TAP_MAX_VEL &&
                Math.abs(this.touchLastX - this.touchStartX) < TAP_MAX_MOVE_PX &&
                Math.abs(this.touchLastY - this.touchStartY) < TAP_MAX_MOVE_PX;
            if (isTap) {
                if (this.hasSuppressTapClick(this.touchStartTarget)) e.preventDefault();
                // tap updates global focus stack
                this.updateFocusStack(this.touchStartTarget);
                const tapEvent: AnyInputEvent = {
                    type: 'tap',
                    position: { x: this.touchLastX, y: this.touchLastY },
                    startTarget: this.touchStartTarget,
                };
                this.emit(tapEvent);
                this.dispatchToBindings(tapEvent, this.focusStack());
            }
            const localStack = this.rebuildStackFromElement(this.touchStartTarget);
            const scrollEnd: AnyInputEvent = {
                type: 'scroll',
                dx: 0, dy: 0,
                velocityX: this.touchVelX,
                velocityY: this.touchVelY,
                phase: 'end',
                position: { x: this.touchLastX, y: this.touchLastY },
                startTarget: this.touchStartTarget,
                source: 'touch',
            };
            this.emit(scrollEnd);
            this.dispatchToBindings(scrollEnd, localStack.length ? localStack : this.focusStack());
            this.touchPhase = 'idle';
            if (Math.abs(this.touchVelX) > inertia.stopSpeed || Math.abs(this.touchVelY) > inertia.stopSpeed) {
                const fling = this.flingVelocity(e.timeStamp);
                if (Math.abs(fling.x) > inertia.stopSpeed || Math.abs(fling.y) > inertia.stopSpeed) {
                    this.startScrollInertia(fling.x, fling.y, 'touch', this.touchStartTarget, this.touchLastX, this.touchLastY);
                }
            }
        } else if (this.touchPhase === 'pinch' && e.touches.length < 2) {
            const event: AnyInputEvent = {
                type: 'pinch',
                scale: this.pinchLastScale,
                scaleDelta: 0,
                center: e.touches.length === 1
                    ? { x: e.touches[0].clientX, y: e.touches[0].clientY }
                    : { x: this.touchLastX, y: this.touchLastY },
                phase: 'end',
                startTarget: this.touchStartTarget,
            };
            this.emit(event);
            const localStack = this.rebuildStackFromElement(this.touchStartTarget);
            this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
            this.touchPhase = 'idle';
        }
    };

    private onTouchCancel = () => {
        this.stopLongPressTimer();
        this.scrollPointerId = null;
        if (this.touchPhase === 'long_press') {
            this.emitLongPress('cancel');
        } else if (this.touchPhase === 'scroll') {
            this.stopScrollInertia();
            const event: AnyInputEvent = {
                type: 'scroll',
                dx: 0, dy: 0,
                velocityX: 0, velocityY: 0,
                phase: 'cancel',
                position: { x: this.touchLastX, y: this.touchLastY },
                startTarget: this.touchStartTarget,
                source: 'touch',
            };
            this.emit(event);
            const localStack = this.rebuildStackFromElement(this.touchStartTarget);
            this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
        } else if (this.touchPhase === 'pinch') {
            const event: AnyInputEvent = {
                type: 'pinch',
                scale: this.pinchLastScale,
                scaleDelta: 0,
                center: { x: this.touchLastX, y: this.touchLastY },
                phase: 'cancel',
                startTarget: this.touchStartTarget,
            };
            this.emit(event);
            const localStack = this.rebuildStackFromElement(this.touchStartTarget);
            this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
        }
        this.touchPhase = 'idle';
    };

    private onMouseDown = (e: MouseEvent) => {
        this.dragActive = true;
        this.dragButton = e.button;
        this.dragStartTarget = e.target instanceof Element ? e.target : null;
        this.dragLastX = e.clientX;
        this.dragLastY = e.clientY;
        const event: AnyInputEvent = {
            type: 'drag',
            dx: 0, dy: 0,
            position: { x: e.clientX, y: e.clientY },
            phase: 'start',
            button: e.button,
            startTarget: this.dragStartTarget,
        };
        this.emit(event);
        const localStack = this.rebuildStackFromElement(this.dragStartTarget);
        this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
    };

    private onMouseMove = (e: MouseEvent) => {
        if (!this.dragActive) return;
        const dx = e.clientX - this.dragLastX;
        const dy = e.clientY - this.dragLastY;
        this.dragLastX = e.clientX;
        this.dragLastY = e.clientY;
        const event: AnyInputEvent = {
            type: 'drag',
            dx, dy,
            position: { x: e.clientX, y: e.clientY },
            phase: 'change',
            button: this.dragButton,
            startTarget: this.dragStartTarget,
        };
        this.emit(event);
        const localStack = this.rebuildStackFromElement(this.dragStartTarget);
        this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
    };

    private onMouseUp = (e: MouseEvent) => {
        if (!this.dragActive) return;
        this.dragActive = false;
        const event: AnyInputEvent = {
            type: 'drag',
            dx: 0, dy: 0,
            position: { x: e.clientX, y: e.clientY },
            phase: 'end',
            button: this.dragButton,
            startTarget: this.dragStartTarget,
        };
        this.emit(event);
        const localStack = this.rebuildStackFromElement(this.dragStartTarget);
        this.dispatchToBindings(event, localStack.length ? localStack : this.focusStack());
    };

    // Under data-suppress-tap-click a tap gives no click; data-keep-tap-click (a selector) names parts that keep it.
    private hasSuppressTapClick(el: Element | null): boolean {
        const marked = el?.closest('[data-suppress-tap-click]');
        if (!marked) return false;
        const keep = marked.getAttribute('data-keep-tap-click');
        return !(keep && el!.closest(keep));
    }
}
