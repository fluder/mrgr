import type { ReactNode } from "react";
import { observable } from "mobx";
import { initComponentStore, noop } from "@/utils/mobx";


export interface ContextMenuOption {
    title: string;
    value: string;
    isDisabled?: boolean;
    // Rich content rendered instead of `title` when present (title stays the plain-text label).
    content?: ReactNode;
    // Second line under the title in small muted text, e.g. why a disabled option can not be picked.
    note?: string;
}

export class ContextMenuStore {
    options: ContextMenuOption[] | null = null;
    isVisible: boolean = false;
    onClose: (() => any) | null = null;
    onSelect: ((value: string) => any) | null = null;
    className: string | null = null;
    focusedOptionIndex: number | null = null;
    x: number | null = null;
    y: number | null = null;
    // What the menu was opened for (e.g. a list row's id); lets the list outline that row while open.
    target: string | null = null;

    constructor() {
        // options may hold React elements (content) -- track by reference, not deeply
        initComponentStore(this, { options: observable.ref });
    }

    show(x: number, y: number, options: ContextMenuOption[], onSelect: (value: string) => void, target: string | null = null) {
        this.target = target;
        this.x = x;
        this.y = y;
        this.options = options;
        this.onSelect = onSelect;
        this.setIsVisible(true);
    }

    setIsVisible(value: boolean) {
        this.focusedOptionIndex = null;
        this.isVisible = value;
    }

    keyDown(e: KeyboardEvent) {
        if (e.key === "ArrowDown") {
            this.focusedOptionIndex = Math.min(
                (this.focusedOptionIndex !== null ? this.focusedOptionIndex : -1) + 1,
                (this.options || []).length - 1
            );
        } else if (e.key === "ArrowUp") {
            this.focusedOptionIndex = Math.max(
                (this.focusedOptionIndex !== null ? this.focusedOptionIndex : -1) - 1,
                0
            );
        } else if (
            (e.key === "Enter" || e.key === "Tab") &&
            this.focusedOptionIndex !== null &&
            this.focusedOptionIndex < (this.options || []).length
        ) {
            if (this.options) {
                this.selectOption(this.focusedOptionIndex);
            }
        } else {
            return;
        }
    }

    selectOption(index: number) {
        const option = this.options![index];
        if (!option.isDisabled) {
            (this.onSelect || noop)(option.value);
            this.close();
        }
    }

    focusOption(index: number) {
        this.focusedOptionIndex = index;
    }

    // The target while the menu is open, else null.
    get openTarget(): string | null {
        return this.isVisible ? this.target : null;
    }

    close() {
        this.isVisible = false;
        this.target = null;
        (this.onClose || noop)();
    }
}
