import { observable, runInAction } from "mobx";
import { appStore } from "@/app_store";
import { CodeSearchContextStore } from "@/app_store/agent";
import { activeCodeSearch } from "@/app_store/code_search";

/** agent.shared.types.code_search.CodeLink: `file` set = exactly one match; else `matches` files match. */
export interface CodeLink { text: string; file: string | null; line: number | null; matches: number }

// Looks like a file reference: `path`, `path:line[:col]`, `path:line-line`, `path#L12`, with a dir or an extension.
const REF = /^[^\s:#`'"<>|*?]+(?::\d+(?:[:-]\d+)?|#L\d+(?:-L?\d+)?)?$/;
const FLUSH_MS = 30;

// A bare name that may be a symbol the language servers know: `HarnessCatalog`, `refresh()`.
const NAME = /^[A-Za-z_$][\w$]{2,}(?:\(\))?$/;

/** Text a Markdown inline code / link target could name a file with, else null. */
export function codeRefText(text: string): string | null {
    const t = text.trim();
    if (!t || t.length > 1000 || t.includes("://") || t.startsWith("#") || /^mailto:/i.test(t)) return null;
    if (!REF.test(t)) return null;
    const path = t.split(/[:#]/)[0];
    return path.includes("/") || /\.[^./]+$/.test(path) ? t : null;
}

/** Text that may name a symbol (resolved by the project's language servers), else null. */
function codeNameText(text: string): string | null {
    const t = text.trim();
    return NAME.test(t) ? t : null;
}

// Ready language servers of the checkout: a name that matched nothing is asked again when this changes.
function readyKey(cs: CodeSearchContextStore): string {
    return Object.values(cs.servers).filter(s => s.status === "ready").map(s => s.server_id).sort().join(",");
}

// Results per code search (= open checkout); undefined = not asked yet / pending, null = no file.
// Names are cached under "<ready servers>|<name>" and sent in their own batch (they may wait for a server).
const cache = new WeakMap<CodeSearchContextStore, Map<string, CodeLink | null>>();
const pending = new WeakMap<CodeSearchContextStore, Set<string>>();
const pendingNames = new WeakMap<CodeSearchContextStore, Set<string>>();

function resultsOf(cs: CodeSearchContextStore): Map<string, CodeLink | null> {
    let m = cache.get(cs);
    if (!m) { m = observable.map<string, CodeLink | null>({}, { deep: false }); cache.set(cs, m); }
    return m;
}

// *key* is the cache key of *text* (the text itself, or "<ready servers>|<name>" for names).
function request(cs: CodeSearchContextStore, text: string, key: string, batches: WeakMap<CodeSearchContextStore, Set<string>>) {
    let set = batches.get(cs);
    if (!set) {
        set = new Set();
        batches.set(cs, set);
        const queued = set;
        setTimeout(async () => {
            batches.delete(cs);
            const entries = [...queued].map(e => JSON.parse(e) as [string, string]);
            let links: CodeLink[] = [];
            // A failed call caches nothing: the texts are asked again on a later render.
            try { links = (await cs.resolve(entries.map(([t]) => t))) ?? []; } catch { return; }
            const byText = new Map(links.map(l => [l.text, l]));
            runInAction(() => { const m = resultsOf(cs); for (const [t, k] of entries) m.set(k, byText.get(t) ?? null); });
        }, FLUSH_MS);
    }
    set.add(JSON.stringify([text, key]));
}

/** What *text* links to in the open checkout (null while pending or when nothing matches).
 * Call from an observer: it re-renders when the answer arrives. */
export function codeLinkFor(text: string): CodeLink | null {
    const cs = activeCodeSearch();
    if (!cs) return null;
    const ref = codeRefText(text);
    const name = ref ? null : codeNameText(text);
    if (!ref && !name) return null;
    const key = ref ?? `${readyKey(cs)}|${name}`;
    const t = (ref ?? name)!;
    const batches = ref ? pending : pendingNames;
    const m = resultsOf(cs);
    if (!m.has(key)) {
        if (!batches.get(cs)?.has(JSON.stringify([t, key]))) request(cs, t, key, batches);
        return null;
    }
    return m.get(key) ?? null;
}

/** One match: open the file in the editor at the line; several: open search with the path. */
export function openCodeLink(link: CodeLink) {
    if (link.file) appStore.state.setActiveFilePath(link.file, link.line ?? undefined);
    else appStore.state.openSearch(link.text.trim().split(/[:#]/)[0]);
    appStore.state.requestSection("code");
}
