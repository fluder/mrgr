import * as monaco from 'monaco-editor';
import { t } from '@/i18n';
import { MonacoEditorStore } from './store';

// A conflict region as 0-based line indices, mirroring the agent's ConflictRegion
// (see agent/shared/types/repository.py). `ours` spans start+1..(base>=0?base:sep),
// `theirs` spans sep+1..end.
export interface Region { start: number; base: number; sep: number; end: number; }

type Kind = 'mine' | 'theirs' | 'both';
const ACTIONS: ReadonlyArray<[string, Kind]> = [
    ['review_accept_mine', 'mine'],
    ['review_accept_theirs', 'theirs'],
    ['review_accept_both', 'both'],
];
// Stash re-apply: git puts the committed side in ours and the stash in theirs.
const STASH_ACTIONS: ReadonlyArray<[string, Kind]> = [
    ['review_accept_committed', 'mine'],
    ['review_accept_stash', 'theirs'],
    ['review_accept_both', 'both'],
];

// Client-side marker scan used both for CodeLens click-time validation and the
// conflict navigator's live count. The authoritative region list for lenses comes
// from store.getConflicts(); the navigator uses this directly on the Monaco model.
export function parseRegions(lines: string[]): Region[] {
    const regions: Region[] = [];
    let start = -1, base = -1, sep = -1;
    for (let i = 0; i < lines.length; i++) {
        const l = lines[i];
        if (l.startsWith('<<<<<<<')) { start = i; base = -1; sep = -1; }
        else if (start < 0) continue;
        else if (l.startsWith('|||||||')) base = i;
        else if (sep < 0 && l.startsWith('=======')) sep = i;
        else if (l.startsWith('>>>>>>>')) { if (sep >= 0) regions.push({ start, base, sep, end: i }); start = -1; base = -1; sep = -1; }
    }
    return regions;
}

function resolvedText(lines: string[], r: Region, kind: Kind, eol: string): string {
    const oursEnd = r.base >= 0 ? r.base : r.sep;
    const ours = lines.slice(r.start + 1, oursEnd);
    const theirs = lines.slice(r.sep + 1, r.end);
    const chosen = kind === 'mine' ? ours : kind === 'theirs' ? theirs : [...ours, ...theirs];
    return chosen.join(eol);
}

// Lines kept visible above a conflict when jumping to it.
const CONTEXT_LINES = 2;

/** Scroll a conflict's start line (1-based) near the top and remember it as the
 * navigator's current target. */
export function revealConflict(code: monaco.editor.IStandaloneCodeEditor, store: MonacoEditorStore, line: number) {
    store._conflictJumpLine = line;
    code.setScrollTop(code.getTopForLineNumber(Math.max(1, line - CONTEXT_LINES)));
}

const activeStores = new Set<MonacoEditorStore>();
// Lens command id per editor instance -- registered once, reused across enable/disable
// cycles (file switches) so we don't leak a command each time.
const cmdByEditor = new WeakMap<monaco.editor.IStandaloneCodeEditor, string | null>();
let providerRegistered = false;

// Fired to make Monaco re-request lenses when the live `conflicts` model updates.
const lensChanged = new monaco.Emitter<void>();
export function fireLensChange() { lensChanged.fire(); }

// The editable code editor backing a store: the std editor, or a diff editor's
// modified (right) side -- that's where markers live and edits are applied.
function codeEditorOf(store: MonacoEditorStore): monaco.editor.IStandaloneCodeEditor | null {
    const ed = store.editor;
    if (!ed) return null;
    return store.diff
        ? (ed as monaco.editor.IStandaloneDiffEditor).getModifiedEditor()
        : (ed as monaco.editor.IStandaloneCodeEditor);
}

function hitFor(model: monaco.editor.ITextModel): { store: MonacoEditorStore; editor: monaco.editor.IStandaloneCodeEditor } | null {
    for (const store of activeStores) {
        const code = codeEditorOf(store);
        if (code && code.getModel() === model) return { store, editor: code };
    }
    return null;
}

function ensureProvider() {
    if (providerRegistered) return;
    providerRegistered = true;
    monaco.languages.registerCodeLensProvider('*', {
        onDidChange: lensChanged.event as unknown as monaco.IEvent<monaco.languages.CodeLensProvider>,
        provideCodeLenses(model) {
            const hit = hitFor(model);
            if (!hit || !hit.store.conflictCommandId || !hit.store.getConflicts) {
                return { lenses: [], dispose() {} };
            }
            // Cheap pre-filter: no start marker -> not conflicted.
            if (!model.getValue().includes('<<<<<<<')) {
                return { lenses: [], dispose() {} };
            }
            const regions = (hit.store.getConflicts() ?? []) as Region[];
            const cmdId = hit.store.conflictCommandId;
            const lineCount = model.getLineCount();
            const actions = hit.store.stashConflict ? STASH_ACTIONS : ACTIONS;
            const lenses: monaco.languages.CodeLens[] = [];
            for (const r of regions) {
                const line = Math.min(r.start + 1, lineCount);
                const range = new monaco.Range(line, 1, line, 1);
                for (const [key, kind] of actions) {
                    lenses.push({ range, command: { id: cmdId, title: t(key as any), arguments: [r, kind] } });
                }
            }
            return { lenses, dispose() {} };
        },
    });
}

function applyResolution(editor: monaco.editor.IStandaloneCodeEditor, store: MonacoEditorStore, region: Region, kind: Kind) {
    const model = editor.getModel();
    if (!model) return;
    const lines = model.getLinesContent();
    const current = parseRegions(lines).find(x => x.start === region.start) ?? region;
    if (!lines[current.start]?.startsWith('<<<<<<<') || !lines[current.end]?.startsWith('>>>>>>>')) return;
    const text = resolvedText(lines, current, kind, model.getEOL());
    const startLine = current.start + 1;
    const endLine = current.end + 1;
    const lineCount = model.getLineCount();
    // When resolving to nothing, extend the range past the >>>>>>> newline so the
    // entire block is removed instead of collapsing into a stray empty line.
    const range = (text === '' && endLine < lineCount)
        ? new monaco.Range(startLine, 1, endLine + 1, 1)
        : new monaco.Range(startLine, 1, endLine, model.getLineMaxColumn(endLine));
    // pushEditOperations bypasses editor.readOnly (executeEdits silently fails when readOnly=true)
    model.pushEditOperations([], [{ range, text, forceMoveMarkers: true }], () => null);
    // Notify the store so editedModified is updated before saveNow fires — without this,
    // saveNow reads stale diffContents (still has conflict markers) and writes them back to
    // disk, which the workspace watcher then reloads, reverting the model.
    store.onChange(model.getValue());
    store.saveNow();

    // Jump to the next remaining conflict (the one that slid into the resolved block's
    // place or below it), wrapping to the first.
    const remaining = parseRegions(model.getLinesContent());
    const next = remaining.find(r => r.start >= current.start) ?? remaining[0];
    if (next) revealConflict(editor, store, next.start + 1);
}

/** Enable the merge-conflict CodeLens for a store's editor (std or diff-modified).
 * Registers the lens command + the global provider; returns a disposer. */
export function attachConflictLens(store: MonacoEditorStore): () => void {
    const code = codeEditorOf(store);
    if (!code) return () => {};
    let cmdId = cmdByEditor.get(code);
    if (cmdId === undefined) {
        cmdId = code.addCommand(0, (_accessor, region, kind) => applyResolution(code, store, region as Region, kind as Kind)) ?? null;
        cmdByEditor.set(code, cmdId);
    }
    store.conflictCommandId = cmdId;
    activeStores.add(store);
    ensureProvider();
    return () => {
        activeStores.delete(store);
        store.conflictCommandId = null;
    };
}
