import { isImeKey } from "@/utils/ime";
import type { ReactNode } from "react";
import { observable } from "mobx";
import { initComponentStore } from "@/utils/mobx";


export interface SelectInputOption {
    title: string;
    value: string;
    isDisabled?: boolean;
    // Options sharing a group are listed under one header (searchable mode only); the closed state shows "group / title".
    group?: string | null;
    // Secondary text shown muted after the title and matched by search (e.g. the raw id).
    hint?: string;
    // Rich content rendered instead of `title` when present (title stays the plain-text label).
    content?: ReactNode;
    // Second line under the title (not in searchable mode), e.g. why a disabled option can not be picked.
    note?: string;
}

// A nested list opened from a pinned row above the main options (searchable mode only).
export interface SelectInputSubmenu {
    key: string;
    title: string;
    value: string | null;
    options: SelectInputOption[];
    onChange: (value: string) => any;
}

// What the keyboard walks: submenu entries first, then the (filtered) options.
type SelectInputRow =
    | { kind: "submenu"; submenu: SelectInputSubmenu }
    | { kind: "option"; option: SelectInputOption };

export class SelectInputStore {
    value: string | null = null;
    options: SelectInputOption[] | null = null;
    isPopupVisible: boolean = false;
    onChange: ((value: string | null) => any) | null = null;
    className: string = "";
    placeholder: string = "";
    searchable: boolean = false;
    searchPlaceholder: string = "";
    // Offer the typed query itself as a value when nothing matches it exactly.
    allowCustom: boolean = false;
    customTitle: ((query: string) => string) | null = null;
    emptyText: string = "";
    placement: "bottom" | "top" = "bottom";
    submenus: SelectInputSubmenu[] | null = null;
    // Replaces the closed-state label (e.g. to also show a submenu's value).
    valueContent: ReactNode = null;
    isDisabled: boolean = false;
    tooltip: string = "";

    activeSubmenuKey: string | null = null;

    query: string = "";
    focusedIndex: number = 0;

    constructor() {
        // options may hold React elements (content) -- track by reference, not deeply
        initComponentStore(this, { options: observable.ref, submenus: observable.ref, valueContent: observable.ref });
    }

    togglePopup() {
        if (this.isPopupVisible) {
            this.hidePopup();
        } else if (!this.isDisabled) {
            this.query = "";
            this.activeSubmenuKey = null;
            const selected = this.rows.findIndex(r => r.kind === "option" && r.option.value === this.value);
            this.focusedIndex = selected >= 0 ? selected : this.submenuRows.length;
            this.isPopupVisible = true;
        }
    }

    hidePopup() {
        this.isPopupVisible = false;
    }

    changeValue(value: string | null) {
        if (this.onChange) {
            this.onChange(value);
        } else {
            this.value = value;
        }
        this.isPopupVisible = false;
    }

    getOption(value: string | null): SelectInputOption | null {
        return this.options?.find(o => o.value === value) ?? null;
    }

    getSubmenuValueTitle(submenu: SelectInputSubmenu): string {
        return submenu.options.find(o => o.value === submenu.value)?.title ?? submenu.value ?? "";
    }

    getTitle(value: string | null): string {
        const option = (this.options ?? []).find(o => o.value === value);
        if (!option) return value ?? "";
        // Closed state has no group header, so keep the group to tell same-named options apart.
        return option.group ? `${option.group} / ${option.title}` : option.title;
    }

    setQuery(query: string) {
        this.query = query;
        // Mark the option typed in full, else the first match.
        // (The custom row also carries the typed text: only a listed option counts.)
        const typed = this.options?.some(o => o.value === query.trim()) ? query.trim() : null;
        const exact = this.rows.findIndex(r => r.kind === "option" && r.option.value === typed);
        this.focusedIndex = exact >= 0 ? exact : this.submenuRows.length;
    }

    get activeSubmenu(): SelectInputSubmenu | null {
        return this.submenus?.find(s => s.key === this.activeSubmenuKey) ?? null;
    }

    get submenuRows(): SelectInputRow[] {
        return (this.submenus ?? []).map(submenu => ({ kind: "submenu", submenu }));
    }

    get rows(): SelectInputRow[] {
        const submenu = this.activeSubmenu;
        if (submenu) return submenu.options.map(option => ({ kind: "option", option }));
        return [...this.submenuRows, ...this.filteredOptions.map(option => ({ kind: "option" as const, option }))];
    }

    openSubmenu(key: string) {
        const submenu = this.submenus?.find(s => s.key === key);
        if (!submenu) return;
        this.activeSubmenuKey = key;
        this.focusedIndex = Math.max(0, submenu.options.findIndex(o => o.value === submenu.value));
    }

    closeSubmenu() {
        const index = this.submenuRows.findIndex(r => r.kind === "submenu" && r.submenu.key === this.activeSubmenuKey);
        this.activeSubmenuKey = null;
        this.focusedIndex = Math.max(0, index);
    }

    activateRow(index: number) {
        const row = this.rows[index];
        if (!row) return;
        if (row.kind === "submenu") {
            this.openSubmenu(row.submenu.key);
            return;
        }
        if (row.option.isDisabled) return;
        const submenu = this.activeSubmenu;
        if (submenu) {
            submenu.onChange(row.option.value);
            this.hidePopup();
        } else {
            this.changeValue(row.option.value);
        }
    }

    get filteredOptions(): SelectInputOption[] {
        const options = this.options ?? [];
        // Every whitespace-separated token must be a substring, so "deep pro" finds "deepseek/deepseek-v4-pro".
        const tokens = this.query.toLowerCase().split(/\s+/).filter(Boolean);
        const matched = tokens.length === 0 ? options : options.filter(o => {
            const haystack = `${o.title} ${o.value} ${o.group ?? ""} ${o.hint ?? ""}`.toLowerCase();
            return tokens.every(t => haystack.includes(t));
        });
        const query = this.query.trim();
        if (this.allowCustom && query && !options.some(o => o.value === query)) {
            const title = this.customTitle ? this.customTitle(query) : query;
            return [...matched, { title, value: query }];
        }
        return matched;
    }

    keyDown(e: React.KeyboardEvent) {
        if (isImeKey(e)) return;
        const count = this.rows.length;
        const focused = this.rows[this.focusedIndex];
        if (e.key === "ArrowDown") {
            this.focusedIndex = Math.min(this.focusedIndex + 1, count - 1);
        } else if (e.key === "ArrowUp") {
            this.focusedIndex = Math.max(this.focusedIndex - 1, 0);
        } else if (e.key === "Enter") {
            this.activateRow(this.focusedIndex);
        } else if (e.key === "ArrowRight" && focused?.kind === "submenu") {
            this.openSubmenu(focused.submenu.key);
        } else if (this.activeSubmenu && (e.key === "ArrowLeft" || e.key === "Backspace" || e.key === "Escape")) {
            this.closeSubmenu();
        } else if (e.key === "Escape") {
            this.hidePopup();
        } else {
            return;
        }
        e.preventDefault();
        // Keep Escape/Enter from also closing or submitting the surrounding dialog.
        e.stopPropagation();
    }

    focusOption(index: number) {
        this.focusedIndex = index;
    }
}
