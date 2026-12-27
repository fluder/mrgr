import type { Binding } from './types';

export const defaultBindings: Binding[] = [
    // ── CodeSection ──────────────────────────────────────────────────────────
    { condition: { eventType: 'key', chord: 'ctrl+w',        focusedComponent: 'codesection' }, actionId: 'codesection:close-tab' },
    { condition: { eventType: 'key', chord: 'meta+w',        focusedComponent: 'codesection' }, actionId: 'codesection:close-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+q',        focusedComponent: 'codesection' }, actionId: 'codesection:prev-tab' },
    { condition: { eventType: 'key', chord: 'meta+q',        focusedComponent: 'codesection' }, actionId: 'codesection:prev-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+pageup',   focusedComponent: 'codesection' }, actionId: 'codesection:prev-tab' },
    { condition: { eventType: 'key', chord: 'meta+pageup',   focusedComponent: 'codesection' }, actionId: 'codesection:prev-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+e',        focusedComponent: 'codesection' }, actionId: 'codesection:next-tab' },
    { condition: { eventType: 'key', chord: 'meta+e',        focusedComponent: 'codesection' }, actionId: 'codesection:next-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+pagedown', focusedComponent: 'codesection' }, actionId: 'codesection:next-tab' },
    { condition: { eventType: 'key', chord: 'meta+pagedown', focusedComponent: 'codesection' }, actionId: 'codesection:next-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+shift+q',  focusedComponent: 'codesection' }, actionId: 'codesection:move-tab-left' },
    { condition: { eventType: 'key', chord: 'meta+shift+q',  focusedComponent: 'codesection' }, actionId: 'codesection:move-tab-left' },
    { condition: { eventType: 'key', chord: 'ctrl+shift+e',  focusedComponent: 'codesection' }, actionId: 'codesection:move-tab-right' },
    { condition: { eventType: 'key', chord: 'meta+shift+e',  focusedComponent: 'codesection' }, actionId: 'codesection:move-tab-right' },
    { condition: { eventType: 'key', chord: 'ctrl+1',        focusedComponent: 'codesection' }, actionId: 'codesection:collapse-tree' },
    { condition: { eventType: 'key', chord: 'meta+1',        focusedComponent: 'codesection' }, actionId: 'codesection:collapse-tree' },
    { condition: { eventType: 'key', chord: 'ctrl+2',        focusedComponent: 'codesection' }, actionId: 'codesection:close-other-tabs' },
    { condition: { eventType: 'key', chord: 'meta+2',        focusedComponent: 'codesection' }, actionId: 'codesection:close-other-tabs' },
    { condition: { eventType: 'key', chord: 'ctrl+s',        focusedComponent: 'codesection' }, actionId: 'codesection:save-file' },
    { condition: { eventType: 'key', chord: 'meta+s',        focusedComponent: 'codesection' }, actionId: 'codesection:save-file' },
    { condition: { eventType: 'key', chord: 'ctrl+s',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:save-file' },
    { condition: { eventType: 'key', chord: 'meta+s',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:save-file' },

    // ── App (global) ─────────────────────────────────────────────────────────
    { condition: { eventType: 'key', chord: 'ctrl+shift+f'  }, actionId: 'app:go-to-code-and-search' },
    { condition: { eventType: 'key', chord: 'ctrl+shift+q'  }, actionId: 'app:go-to-code-and-search' },
    { condition: { eventType: 'key', chord: 'ctrl+shift+e'  }, actionId: 'app:go-to-code-and-search' },
    { condition: { eventType: 'key', chord: 'alt+e'         }, actionId: 'app:go-to-code-and-search' },
    { condition: { eventType: 'key', chord: 'ctrl+3'        }, actionId: 'app:toggle-agent' },
    { condition: { eventType: 'key', chord: 'meta+3'        }, actionId: 'app:toggle-agent' },

    // ── Tab rows (registered only while a tab is dragged) ────────────────────
    { condition: { eventType: 'key', chord: 'escape'        }, actionId: 'tabs:cancel-drag', capture: true },

    // ── Replay debug (recorded accounts only; the action checks it) ──────────
    { condition: { eventType: 'key', chord: 'ctrl+]'        }, actionId: 'replay-debug:add-mark', capture: true },
    { condition: { eventType: 'key', chord: 'meta+]'        }, actionId: 'replay-debug:add-mark', capture: true },

    // ── BranchSelect ─────────────────────────────────────────────────────────
    { condition: { eventType: 'key', chord: 'escape', focusedComponent: 'branch-select' }, actionId: 'branch-select:close-dropdown' },

    // ── Dialog ───────────────────────────────────────────────────────────────
    { condition: { eventType: 'key', chord: 'escape', focusedComponent: 'dialog'        }, actionId: 'dialog:close' },

    // ── SettingsModal ────────────────────────────────────────────────────────
    { condition: { eventType: 'key', chord: 'escape', focusedComponent: 'settings-modal' }, actionId: 'settings-modal:close' },

    // ── ReviewSection ─────────────────────────────────────────────────────────
    { condition: { eventType: 'key', chord: 'ctrl+w',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:close-tab' },
    { condition: { eventType: 'key', chord: 'meta+w',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:close-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+q',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:prev-tab' },
    { condition: { eventType: 'key', chord: 'meta+q',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:prev-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+pageup',   focusedComponent: 'reviewsection' }, actionId: 'reviewsection:prev-tab' },
    { condition: { eventType: 'key', chord: 'meta+pageup',   focusedComponent: 'reviewsection' }, actionId: 'reviewsection:prev-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+e',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:next-tab' },
    { condition: { eventType: 'key', chord: 'meta+e',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:next-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+pagedown', focusedComponent: 'reviewsection' }, actionId: 'reviewsection:next-tab' },
    { condition: { eventType: 'key', chord: 'meta+pagedown', focusedComponent: 'reviewsection' }, actionId: 'reviewsection:next-tab' },
    { condition: { eventType: 'key', chord: 'ctrl+shift+q',  focusedComponent: 'reviewsection' }, actionId: 'reviewsection:move-tab-left' },
    { condition: { eventType: 'key', chord: 'meta+shift+q',  focusedComponent: 'reviewsection' }, actionId: 'reviewsection:move-tab-left' },
    { condition: { eventType: 'key', chord: 'ctrl+shift+e',  focusedComponent: 'reviewsection' }, actionId: 'reviewsection:move-tab-right' },
    { condition: { eventType: 'key', chord: 'meta+shift+e',  focusedComponent: 'reviewsection' }, actionId: 'reviewsection:move-tab-right' },
    { condition: { eventType: 'key', chord: 'ctrl+2',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:close-other-tabs' },
    { condition: { eventType: 'key', chord: 'meta+2',        focusedComponent: 'reviewsection' }, actionId: 'reviewsection:close-other-tabs' },
];
