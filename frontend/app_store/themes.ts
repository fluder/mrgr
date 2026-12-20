// Built-in theme colours for the editable tokens, and the resolver for user themes.
// base.css renders the built-in themes; this table mirrors it so the theme editor knows
// the base value of every token (to show it and to reset a colour). Keep both in sync.

export interface CustomTheme {
    id: string;
    name: string;
    base: string;          // id of a built-in theme
    colors: Record<string, string>;   // ONLY the changed tokens (key = TOKEN_KEYS entry)
}

export const DEFAULT_THEME_ID = "darcula";
export const CUSTOM_THEME_PREFIX = "custom-";
export const MAX_CUSTOM_THEMES = 30;
export const MAX_THEME_NAME = 40;

export interface ThemeTokenGroup {
    id: "surfaces" | "text" | "accent" | "borders" | "status" | "diff" | "terminal";
    tokens: string[];      // keys; the CSS variable is --color-<key>
}

export const TOKEN_GROUPS: ThemeTokenGroup[] = [
    { id: "surfaces", tokens: ["bg", "bg-2", "bg-3", "input-bg"] },
    { id: "text",     tokens: ["text", "text-muted", "on-accent"] },
    { id: "accent",   tokens: ["accent", "accent-hover", "input-border-focus"] },
    { id: "borders",  tokens: ["border", "input-border"] },
    { id: "status",   tokens: ["error", "success", "warning"] },
    { id: "diff",     tokens: ["diff-add", "diff-del", "diff-modified"] },
    { id: "terminal", tokens: ["terminal-bg", "terminal-text"] },
];

export const TOKEN_KEYS: string[] = TOKEN_GROUPS.flatMap(g => g.tokens);

const TOKEN_KEYS_ORDER = ["bg", "bg-2", "bg-3", "input-bg", "terminal-bg", "text", "text-muted", "terminal-text", "on-accent", "accent", "accent-hover", "input-border-focus", "border", "input-border", "error", "success", "warning", "diff-add", "diff-del", "diff-modified"];
const T = (v: string[]): Record<string, string> => Object.fromEntries(TOKEN_KEYS_ORDER.map((k, i) => [k, v[i]]));

export const BUILTIN_THEME_COLORS: Record<string, Record<string, string>> = {
    darcula: T(["#232425", "#2f3032", "#393a3c", "#2f3032", "#1b1c1d", "#bbbbbb", "#808080", "#bbbbbb", "#ffffff", "#2f65ca", "#4e80d9", "#2f65ca", "#414245", "#414245", "#f48771", "#22c55e", "#c69026", "#6ca35e", "#e05c5c", "#e2c081"]),
    dark:    T(["#1e1e1e", "#252526", "#2d2d2d", "#3c3c3c", "#181818", "#d4d4d4", "#858585", "#d4d4d4", "#ffffff", "#007acc", "#0098ff", "#007fd4", "#3c3c3c", "#3c3c3c", "#f14c4c", "#22c55e", "#c69026", "#6ca35e", "#e05c5c", "#e2c081"]),
    monokai: T(["#272822", "#2e2f2a", "#3a3b35", "#3e3d32", "#1e1f1a", "#f8f8f2", "#75715e", "#f8f8f2", "#272822", "#a6e22e", "#c8f050", "#a6e22e", "#3e3d32", "#49483e", "#f92672", "#22c55e", "#c69026", "#6ca35e", "#e05c5c", "#e2c081"]),
    dracula: T(["#282a36", "#21222c", "#343746", "#44475a", "#1e1f29", "#f8f8f2", "#6272a4", "#f8f8f2", "#ffffff", "#bd93f9", "#cda8ff", "#bd93f9", "#44475a", "#44475a", "#ff5555", "#22c55e", "#c69026", "#6ca35e", "#e05c5c", "#e2c081"]),
    phosphor: T(["#0d1017", "#151922", "#1d222c", "#1d222c", "#090b10", "#e6edf3", "#8f98a5", "#e6edf3", "#0d1017", "#40b950", "#5fd16e", "#40b950", "#262c36", "#2f3642", "#f85149", "#40b950", "#d29922", "#4fb86a", "#e05c5c", "#e2c081"]),
    light:   T(["#ffffff", "#f3f3f3", "#e8e8e8", "#ffffff", "#1e1e1e", "#1e1e1e", "#6e6e6e", "#d4d4d4", "#ffffff", "#005fb8", "#0078d4", "#005fb8", "#d4d4d4", "#cecece", "#e51400", "#1a7f37", "#9a6700", "#2e7d32", "#c62828", "#9a6700"]),
};

const HEX_RE = /^#[0-9a-fA-F]{6}$/;

export function isHexColor(v: string): boolean {
    return HEX_RE.test(v);
}

export function isCustomThemeId(id: string): boolean {
    return id.startsWith(CUSTOM_THEME_PREFIX);
}

export function newCustomThemeId(): string {
    return CUSTOM_THEME_PREFIX + Math.random().toString(36).slice(2, 10);
}

export interface ResolvedTheme {
    base: string;                       // built-in theme id used for data-theme and Monaco
    overrides: Record<string, string>;  // valid, known tokens only
}

// A selected id -> built-in base + overrides. An unknown custom id falls back to the default theme.
export function resolveTheme(id: string, customThemes: CustomTheme[] | undefined): ResolvedTheme {
    if (!isCustomThemeId(id)) return { base: BUILTIN_THEME_COLORS[id] ? id : DEFAULT_THEME_ID, overrides: {} };
    const custom = (customThemes ?? []).find(c => c.id === id);
    if (!custom) return { base: DEFAULT_THEME_ID, overrides: {} };
    const base = BUILTIN_THEME_COLORS[custom.base] ? custom.base : DEFAULT_THEME_ID;
    const overrides: Record<string, string> = {};
    for (const key of TOKEN_KEYS) {
        const v = custom.colors?.[key];
        if (typeof v === "string" && isHexColor(v)) overrides[key] = v;
    }
    return { base, overrides };
}

// Colour of a token as the theme shows it: override or the base value.
export function themeColor(theme: CustomTheme, key: string): string {
    const v = theme.colors[key];
    return v && isHexColor(v) ? v : (BUILTIN_THEME_COLORS[theme.base] ?? BUILTIN_THEME_COLORS[DEFAULT_THEME_ID])[key];
}
