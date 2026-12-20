import { appStore } from "@/app_store";
import {
    CodeSearchContextStore,
    ManagedRepositorySessionStore,
    PhysicalRepositoryStore,
    SandboxContainerStore,
} from "@/app_store/agent";

/** Code search of the session's active container (paths are relative to its root,
 * same as the code tab paths), or null when there's none. */
export function activeCodeSearch(): CodeSearchContextStore | null {
    const c = appStore.agent?.session?.container;
    if (c instanceof PhysicalRepositoryStore || c instanceof ManagedRepositorySessionStore) return c.workspace?.code_search ?? null;
    if (c instanceof SandboxContainerStore) return c.code_search ?? null;
    return null;
}

/** A text match as the agent's code search returns it (agent.shared.types.code_search.TextMatch). */
export interface CodeTextMatch { file: string; line: number; column: number; length: number; preview: string }

const MAX_PREVIEW = 300;  // same width as the agent's previews

/** Matches of *query* in the files of an overlay (path -> content, null = deleted in the overlay), in the
 * agent search's shape: one per match, 1-based line/column in characters. Throws on an invalid regex. */
export function searchOverlayFiles(files: Map<string, string | null>, query: string, caseSensitive: boolean,
                                   regex: boolean, limit: number): { text: CodeTextMatch[]; truncated: boolean } {
    const source = regex ? query : query.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const re = new RegExp(source, caseSensitive ? "g" : "gi");
    const text: CodeTextMatch[] = [];
    for (const path of [...files.keys()].sort()) {
        const content = files.get(path);
        if (content == null) continue;
        const lines = content.split("\n");
        for (let i = 0; i < lines.length; i++) {
            const line = lines[i].replace(/\r$/, "");
            re.lastIndex = 0;
            for (let m = re.exec(line); m; m = re.exec(line)) {
                if (m[0].length === 0) { re.lastIndex++; continue; }
                if (text.length >= limit) return { text, truncated: true };
                const col = [...line.slice(0, m.index)].length;
                const len = [...m[0]].length;
                let preview = line;
                if (preview.length > MAX_PREVIEW) {
                    const start = Math.max(0, Math.min(col - Math.floor(MAX_PREVIEW / 3), line.length - MAX_PREVIEW));
                    preview = line.slice(start, start + MAX_PREVIEW);
                }
                text.push({ file: path, line: i + 1, column: col + 1, length: len, preview });
            }
        }
    }
    return { text, truncated: false };
}

/** Branch text matches with the overlay's files put in: matches in files the overlay changes or deletes are
 * replaced by the overlay's matches, the result stays sorted by path. */
export function mergeOverlayMatches(branch: CodeTextMatch[], overlayFiles: Map<string, string | null>,
                                    overlay: CodeTextMatch[]): CodeTextMatch[] {
    const kept = branch.filter(m => !overlayFiles.has(m.file));
    const byFile = (a: CodeTextMatch, b: CodeTextMatch) => (a.file < b.file ? -1 : a.file > b.file ? 1 : 0);
    // Stable sort: matches of one file keep their line order.
    return [...kept, ...overlay].sort(byFile);
}
