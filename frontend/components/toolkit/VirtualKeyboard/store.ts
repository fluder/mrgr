import type { IconName } from "@/components/toolkit/Icon";
import { initComponentStore, noop } from "@/utils/mobx";


const ALPHA_ROWS: string[][] = [
    ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
    ["a", "s", "d", "f", "g", "h", "j", "k", "l"],
    ["Shift", "z", "x", "c", "v", "b", "n", "m", "Backspace"],
    ["123", ",", " ", ".", "Enter"],
];

const NUM_ROWS: string[][] = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["-", "/", ":", ";", "(", ")", "$", "&", "@", '"'],
    [".", ",", "?", "!", "'", "_", "=", "Backspace"],
    ["ABC", " ", "Enter"],
];

// Keys that shouldn't auto-repeat (modifiers / layer switches).
const NO_REPEAT = new Set(["Shift", "123", "ABC"]);

// Delay before first repeat fires, then interval between repeats (ms).
const REPEAT_DELAY = 500;
const REPEAT_INTERVAL = 50;

// Two taps on Shift closer together than this (ms) lock capitals.
const DOUBLE_TAP = 350;

type Layer = "alpha" | "num";

export class VirtualKeyboardStore {
    // True for an Enter that made a new line: the keyboard then stays open.
    onKey: (key: string) => boolean | void = noop as any;
    onCursorMove: (pos: number) => void = noop as any;
    onClose: (() => void) | null = null;
    onHeightChange: ((height: number) => void) | null = null;
    visible: boolean = false;
    disableAutoClose: boolean = false;
    value: string = "";
    placeholder: string = "";
    cursorPos: number = 0;
    selStart: number = 0;
    selEnd: number = 0;
    showEmbedded: boolean = false;

    shifted: boolean = false;
    shiftLocked: boolean = false;  // capitals stay on: shifted is true too
    layer: Layer = "alpha";
    collapsed: boolean = false;
    enableSplitter: boolean = false;
    password: boolean = false;

    onVisibilityChange: ((visible: boolean) => void) | null = null;
    onCollapsedChange: ((collapsed: boolean) => void) | null = null;

    // Timer IDs — not reactive, excluded from MobX via overrides.
    _repeatDelay: ReturnType<typeof setTimeout> | null = null;
    _repeatInterval: ReturnType<typeof setInterval> | null = null;
    _shiftTappedAt = 0;

    constructor() {
        initComponentStore(this, {
            _repeatDelay: false,
            _repeatInterval: false,
            _shiftTappedAt: false,
            onHeightChange: false,
            onVisibilityChange: false,
            onCollapsedChange: false,
        });
    }

    setCollapsed(value: boolean) {
        if (this.collapsed === value) return;
        this.collapsed = value;
        this.onCollapsedChange?.(value);
    }

    get rows(): string[][] {
        return this.layer === "alpha" ? ALPHA_ROWS : NUM_ROWS;
    }

    handleKey(key: string) {
        if (key === "Shift") { this.tapShift(); return; }
        if (key === "123") { this.layer = "num"; return; }
        if (key === "ABC") { this.layer = "alpha"; this.shifted = this.shiftLocked; return; }
        if (key.length === 1 && this.shifted && this.layer === "alpha") {
            this.onKey(key.toUpperCase());
            this.shifted = this.shiftLocked;
            return;
        }
        const newLine = this.onKey(key);
        if (key === "Enter") {
            if (!this.disableAutoClose && !newLine) this.onClose?.();
            return;
        }
        // Return to alpha after picking a non-numeric character from the num layer.
        // Digits and Backspace stay on num so multiple numbers can be entered.
        if (this.layer === "num" && key !== "Backspace" && key !== " " && !/^\d$/.test(key)) {
            this.layer = "alpha";
        }
    }

    // Off -> one capital. A second tap right after it locks; a later one, or any tap while locked, turns it off.
    tapShift() {
        const now = performance.now();
        if (this.shifted && !this.shiftLocked && now - this._shiftTappedAt < DOUBLE_TAP) {
            this.shiftLocked = true;
            return;
        }
        this.shifted = !this.shifted;
        this.shiftLocked = false;
        this._shiftTappedAt = now;
    }

    unlockShift() {
        if (!this.shiftLocked) return;
        this.shiftLocked = false;
        this.shifted = false;
    }

    stopRepeat() {
        if (this._repeatDelay !== null) { clearTimeout(this._repeatDelay); this._repeatDelay = null; }
        if (this._repeatInterval !== null) { clearInterval(this._repeatInterval); this._repeatInterval = null; }
    }

    startRepeat(key: string) {
        if (NO_REPEAT.has(key)) return;
        this.stopRepeat();
        this._repeatDelay = setTimeout(() => {
            this._repeatInterval = setInterval(() => this.handleKey(key), REPEAT_INTERVAL);
        }, REPEAT_DELAY);
    }

    getLabel(key: string): string | { icon: IconName } {
        if (key === "Backspace") return { icon: "backspace" };
        if (key === " ") return "space";
        if (key === "Enter") return { icon: "enter" };
        if (key === "Shift") return { icon: this.shiftLocked ? "caps-lock" : this.shifted ? "shift-on" : "shift" };
        if (key.length === 1 && this.shifted && this.layer === "alpha") return key.toUpperCase();
        return key;
    }

    getKeyClass(key: string): string {
        const cls = ["vkb__key"];
        if (key === " ") cls.push("vkb__key--space");
        else if (key === "Enter") cls.push("vkb__key--enter");
        else if (key === "Backspace") cls.push("vkb__key--backspace");
        else if (key === "Shift") {
            cls.push("vkb__key--shift");
            if (this.shiftLocked) cls.push("vkb__key--locked");
            else if (this.shifted) cls.push("vkb__key--active");
        } else if (key === "123" || key === "ABC") cls.push("vkb__key--layer");
        return cls.join(" ");
    }
    
    applyVisible(value: boolean) {
        this.visible = value;
        if (!value) {
            this.stopRepeat();
        }
        this.onVisibilityChange?.(value);
    }

    dispose() {
        this.stopRepeat();
    }
}
