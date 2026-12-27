export type GesturePhase = 'start' | 'change' | 'end' | 'cancel';

export interface Point {
    x: number;
    y: number;
}

export interface InputModifiers {
    ctrl: boolean;
    meta: boolean;
    shift: boolean;
    alt: boolean;
}

export interface KeyInputEvent {
    type: 'key';
    chord: string;
    modifiers: InputModifiers;
    originalEvent: KeyboardEvent;
}

export interface PinchInputEvent {
    type: 'pinch';
    // Cumulative scale relative to gesture start (1.0 = no change)
    scale: number;
    // Incremental change since last 'change' event
    scaleDelta: number;
    center: Point;
    phase: GesturePhase;
    startTarget: Element | null;
}

export interface CtrlWheelInputEvent {
    type: 'ctrl_wheel';
    deltaY: number;
    position: Point;
    startTarget: Element | null;
    originalEvent: WheelEvent;
}

export interface ScrollInputEvent {
    type: 'scroll';
    dx: number;
    dy: number;
    velocityX: number;
    velocityY: number;
    phase: GesturePhase;
    position: Point;
    startTarget: Element | null;
    source: 'touch' | 'touchpad' | 'wheel';
    // Keys held, on wheel-derived events only.
    modifiers?: InputModifiers;
    // Present on synthetic post-lift events emitted by the inertia loop.
    inertia?: true;
}

export interface DragInputEvent {
    type: 'drag';
    dx: number;
    dy: number;
    position: Point;
    phase: GesturePhase;
    button: number;
    startTarget: Element | null;
}

export interface TapInputEvent {
    type: 'tap';
    position: Point;
    startTarget: Element | null;
}

// One finger held still. A handler that returns true on 'start' takes over the rest of the touch: no scroll, tap or fling, its moves arrive as 'change'. Unclaimed, the touch goes on as before.
export interface LongPressInputEvent {
    type: 'long_press';
    position: Point;
    phase: GesturePhase;
    startTarget: Element | null;
}

export type AnyInputEvent =
    | LongPressInputEvent
    | KeyInputEvent
    | PinchInputEvent
    | CtrlWheelInputEvent
    | ScrollInputEvent
    | DragInputEvent
    | TapInputEvent;

export interface BindingCondition {
    eventType: AnyInputEvent['type'];
    chord?: string;            // for 'key' events: full chord string e.g. 'ctrl+w'
    focusedComponent?: string; // if set, only fires when this component is in the focus stack; undefined = global
}

export interface Binding {
    condition: BindingCondition;
    actionId: string;          // 'componentName:actionName'
    // Key bindings only: handled in the capture phase, before any element (e.g. the code editor) sees the key; the key is then consumed.
    capture?: boolean;
}
