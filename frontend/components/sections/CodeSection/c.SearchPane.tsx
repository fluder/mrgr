import React, { useEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { appStore } from "@/app_store";
import { activeCodeSearch, mergeOverlayMatches, searchOverlayFiles } from "@/app_store/code_search";
import { t } from "@/i18n";
import { ServerLogDialog } from "./c.ServerLogDialog";
import { TextInput } from "@/components/toolkit/TextInput";
import { Icon } from "@/components/toolkit/Icon";

// Shapes of agent.shared.types.code_search (the generated RPC method returns `any`).
interface TextMatch { file: string; line: number; column: number; length: number; preview: string }
interface SymbolMatch { name: string; kind: number; kind_name: string; container: string; file: string; line: number; column: number; server_id: string }
interface CodeSearchResult { query: string; symbols: SymbolMatch[]; text: TextMatch[]; truncated: boolean }

const DEBOUNCE_MS = 250;
const LIMIT = 1000;

type FileGroup = { file: string; matches: TextMatch[] };

function groupByFile(matches: TextMatch[]): FileGroup[] {
    const groups: FileGroup[] = [];
    for (const m of matches) {
        const last = groups[groups.length - 1];
        if (last && last.file === m.file) last.matches.push(m);
        else groups.push({ file: m.file, matches: [m] });
    }
    return groups;
}

// Highlights the match the backend reported (column/length are in characters, 1-based column).
// The preview may be a window of a long line; fall back to a plain text find there.
function highlightMatch(match: TextMatch, query: string, regex: boolean): React.ReactNode {
    const text = match.preview;
    let idx = match.column - 1;
    let len = match.length;
    if (idx < 0 || idx + len > text.length || (!regex && text.slice(idx, idx + len).toLowerCase() !== query.toLowerCase())) {
        idx = regex ? -1 : text.toLowerCase().indexOf(query.toLowerCase());
        len = query.length;
    }
    if (idx < 0 || len <= 0) return text.trim();
    const before = text.slice(0, idx).trimStart();
    return (
        <>
            {before}
            <mark className="code_section__search_highlight">{text.slice(idx, idx + len)}</mark>
            {text.slice(idx + len)}
        </>
    );
}

// One or two letters per LSP symbol kind; the group picks the badge colour.
// (A Map: "constructor" as an object key clashes with Object.prototype.constructor.)
const KIND_BADGE = new Map<string, [string, string]>([
    ["class", ["C", "type"]], ["interface", ["I", "type"]], ["struct", ["S", "type"]], ["enum", ["E", "type"]],
    ["type_parameter", ["T", "type"]], ["module", ["M", "module"]], ["namespace", ["N", "module"]], ["package", ["P", "module"]],
    ["function", ["ƒ", "func"]], ["method", ["m", "func"]], ["constructor", ["c", "func"]], ["operator", ["o", "func"]],
    ["variable", ["v", "var"]], ["constant", ["K", "var"]], ["property", ["p", "var"]], ["field", ["f", "var"]],
    ["enum_member", ["e", "var"]], ["event", ["ev", "var"]], ["key", ["k", "var"]],
]);

function KindBadge({ kind }: { kind: string }) {
    const [letter, group] = KIND_BADGE.get(kind) ?? ["·", "other"];
    return <span className={`code_section__search_kind code_section__search_kind--${group}`} title={kind.replace("_", " ")}>{letter}</span>;
}

type ServerState = "none" | "idle" | "starting" | "ready" | "failed";

// Language servers of the open project: a status button in the pane header and a list under it.
const ServersStatus = observer(function ServersStatus({ open, onToggle }: { open: boolean; onToggle: () => void }) {
    const codeSearch = activeCodeSearch();
    const servers = codeSearch ? Object.values(codeSearch.servers) : [];
    const state: ServerState = servers.length === 0 ? "none"
        : servers.some(s => s.status === "failed") ? "failed"
        : servers.some(s => s.status === "starting") ? "starting"
        : servers.some(s => s.status === "ready") ? "ready" : "idle";
    return (
        <Clickable onClick={onToggle}>
            <button
                className={`code_section__lsp_status code_section__lsp_status--${state}` + (open ? " code_section__lsp_status--open" : "")}
                title={t("code_search_lsp_title")}
            >{"{ }"}</button>
        </Clickable>
    );
});

const ServersList = observer(function ServersList() {
    const codeSearch = activeCodeSearch();
    const servers = codeSearch ? Object.values(codeSearch.servers) : [];
    const [busy, setBusy] = useState<string | null>(null);
    const [logOf, setLogOf] = useState<{ id: string; name: string } | null>(null);
    const retry = async (id: string) => {
        setBusy(id);
        try { await codeSearch?.retry_server(id); } catch { /* the run shows the error */ } finally { setBusy(null); }
    };
    return (
        <div className="code_section__lsp_list">
            {servers.length === 0 && <div className="code_section__lsp_empty">{t("code_search_lsp_none")}</div>}
            {servers.map(s => (
                <div key={s.server_id} className="code_section__lsp_row">
                    <span className={`code_section__lsp_dot code_section__lsp_dot--${s.status}`} />
                    <span className="code_section__lsp_name">{s.name || s.server_id}</span>
                    <span className="code_section__lsp_langs">{s.languages.join(", ")}</span>
                    <span className="code_section__lsp_state" title={s.error || undefined}>
                        {t(`code_search_lsp_${s.status}` as any)}{s.error ? `: ${s.error}` : ""}
                    </span>
                    {s.status === "failed" && (
                        <Clickable onClick={() => retry(s.server_id)}>
                            <button className="code_section__lsp_retry" disabled={busy === s.server_id}>{t("code_search_lsp_retry")}</button>
                        </Clickable>
                    )}
                    <Clickable onClick={() => setLogOf({ id: s.server_id, name: s.name || s.server_id })}>
                        <button className="code_section__lsp_log_btn" title={t("code_search_lsp_log")} aria-label={t("code_search_lsp_log")}>
                            <svg style={{ width: "0.8125rem", height: "0.8125rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
                                <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" /><path d="M14 3v5h5" /><path d="M9 13h6M9 17h6" />
                            </svg>
                        </button>
                    </Clickable>
                </div>
            ))}
            {logOf && codeSearch && (
                <ServerLogDialog codeSearch={codeSearch} serverId={logOf.id} name={logOf.name} onClose={() => setLogOf(null)} />
            )}
            <Clickable onClick={() => appStore.state.requestSettings("language-servers")}>
                <button className="code_section__lsp_settings">{t("code_search_lsp_settings")}</button>
            </Clickable>
        </div>
    );
});

export const SearchPane = observer(({ onClose }: { onClose: () => void }) => {
    const [query, setQuery] = useState("");
    const [caseSensitive, setCaseSensitive] = useState(false);
    const [regex, setRegex] = useState(false);
    const [result, setResult] = useState<CodeSearchResult | null>(null);
    const [searching, setSearching] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [serversOpen, setServersOpen] = useState(false);
    const seq = useRef(0);
    const inputWrapRef = useRef<HTMLDivElement>(null);
    // Bumped per incoming query request; the effect below runs after the new text is rendered.
    const [selectTick, setSelectTick] = useState(0);
    const codeSearch = activeCodeSearch();
    // A language server that becomes ready adds definitions: search again then.
    const readyServers = codeSearch
        ? Object.values(codeSearch.servers).filter(s => s.status === "ready").map(s => s.server_id).sort().join(",")
        : "";

    // With an overlay selected its changed files are searched too (their branch matches are replaced); a new
    // hand-in or another overlay searches again.
    const overlay = appStore.overlay;
    const overlayKey = overlay.current
        ? `${overlay.currentRev ?? ""}\0${[...overlay.currentChanges.keys()].join("\0")}`
        : "";

    // A query sent from elsewhere (an agent code link with several matches) replaces the typed one.
    const queryRequest = appStore.state.searchQueryRequest;
    useEffect(() => {
        const q = appStore.state.takeSearchQueryRequest();
        if (q !== null) {
            setQuery(q);
            setSelectTick(n => n + 1);
        }
    }, [queryRequest]);

    // Bring the focus to the field and select the text so typing replaces it (pane already open or just mounted).
    useEffect(() => {
        if (selectTick === 0) return;
        const input = inputWrapRef.current?.querySelector("input");
        if (!input) return;
        // The shared input renders its new value one store update later; set it now so the selection is not reset by it.
        if (input.value !== query) input.value = query;
        input.focus();
        input.select();
    }, [selectTick]);

    // Debounced search; a newer query (or option change) makes older responses stale.
    useEffect(() => {
        const n = ++seq.current;
        if (!query.trim() || !codeSearch) {
            setResult(null);
            setSearching(false);
            setError(null);
            return;
        }
        setSearching(true);
        const timer = setTimeout(async () => {
            try {
                const [r, files] = await Promise.all([
                    codeSearch.search(query, caseSensitive, regex, LIMIT) as Promise<CodeSearchResult>,
                    overlayKey ? appStore.overlay.searchContents() : Promise.resolve(undefined),
                ]);
                if (n !== seq.current) return;
                if (files) {
                    const o = searchOverlayFiles(files, query, caseSensitive, regex, LIMIT);
                    r.text = mergeOverlayMatches(r.text, files, o.text).slice(0, LIMIT);
                    r.truncated = r.truncated || o.truncated;
                }
                setResult(r);
                setError(null);
            } catch (e: any) {
                if (n !== seq.current) return;
                setResult(null);
                setError(e?.message ?? String(e));
            } finally {
                if (n === seq.current) setSearching(false);
            }
        }, DEBOUNCE_MS);
        return () => clearTimeout(timer);
    }, [query, caseSensitive, regex, codeSearch, readyServers, overlayKey]);

    // Esc closes the pane while focus is inside it (input or results).
    const handleKeyDown = (e: React.KeyboardEvent) => {
        if (e.key === "Escape" && !e.nativeEvent.isComposing) onClose();
    };

    const hasQuery = query.trim().length > 0;
    const groups = result ? groupByFile(result.text) : [];
    const symbols = result?.symbols ?? [];
    const total = result?.text.length ?? 0;

    return (
        <div className="code_section__search_pane" tabIndex={-1} onKeyDown={handleKeyDown}>
            <div className="code_section__pane_label">
                <span>{t("code_search_title")}</span>
                <span className="code_section__pane_label_spacer" />
                <ServersStatus open={serversOpen} onToggle={() => setServersOpen(!serversOpen)} />
                <Clickable onClick={onClose}>
                    <button className="code_section__collapse_btn" title={t("code_search_close")}><Icon name="x" line /></button>
                </Clickable>
            </div>
            <div className="code_section__search_input_wrap" ref={inputWrapRef}>
                <TextInput
                    autoFocus
                    className="code_section__search_input"
                    placeholder={t("code_search_placeholder")}
                    value={query}
                    onChange={setQuery}
                />
                <Clickable onClick={() => setCaseSensitive(!caseSensitive)}>
                    <button
                        className={"code_section__search_toggle" + (caseSensitive ? " code_section__search_toggle--on" : "")}
                        title={t("code_search_case")}
                    >Aa</button>
                </Clickable>
                <Clickable onClick={() => setRegex(!regex)}>
                    <button
                        className={"code_section__search_toggle" + (regex ? " code_section__search_toggle--on" : "")}
                        title={t("code_search_regex")}
                    >.*</button>
                </Clickable>
            </div>
            {serversOpen && <ServersList />}
            {hasQuery && error && <div className="code_section__search_error">{error}</div>}
            {hasQuery && !error && (
                <div className="code_section__search_meta">
                    {searching && !result
                        ? t("code_search_searching")
                        : total === 0 && symbols.length === 0
                            ? (searching ? t("code_search_searching") : t("code_search_none"))
                            : (symbols.length ? t("code_search_symbols_count").replace("{n}", String(symbols.length)) + " · " : "")
                                + t("code_search_count").replace("{n}", String(total)).replace("{files}", String(groups.length))
                                + (result?.truncated ? " " + t("code_search_truncated").replace("{n}", String(total)) : "")}
                </div>
            )}
            <div className="code_section__search_results">
                {!codeSearch && <div className="code_section__search_hint">{t("code_search_no_project")}</div>}
                {codeSearch && !hasQuery && <div className="code_section__search_hint">{t("code_search_hint")}</div>}
                {hasQuery && symbols.length > 0 && (
                    <div className="code_section__search_file_group">
                        {symbols.map((sym, i) => (
                            <Clickable key={`${sym.file}:${sym.line}:${sym.name}:${i}`} onClick={() => appStore.state.setActiveFilePath(sym.file, sym.line)}>
                                <div className="code_section__search_symbol_row" title={`${sym.file}:${sym.line}`}>
                                    <KindBadge kind={sym.kind_name} />
                                    <span className="code_section__search_symbol_name">{sym.name}</span>
                                    {sym.container && <span className="code_section__search_symbol_container">{sym.container}</span>}
                                    <span className="code_section__search_symbol_file">{sym.file.split("/").pop()}:{sym.line}</span>
                                </div>
                            </Clickable>
                        ))}
                    </div>
                )}
                {hasQuery && groups.map(group => (
                    <div key={group.file} className="code_section__search_file_group">
                        <div className="code_section__search_file_header">
                            <span className="code_section__search_file_icon" />
                            <span className="code_section__search_file_name">{group.file.split("/").pop()}</span>
                            <span className="code_section__search_file_dir">{group.file.split("/").slice(0, -1).join("/")}</span>
                            <span className="code_section__search_match_badge">{group.matches.length}</span>
                        </div>
                        {group.matches.map((match, i) => (
                            <Clickable key={i} onClick={() => appStore.state.setActiveFilePath(match.file, match.line)}>
                                <div className="code_section__search_match_row" title={`${match.file}:${match.line}`}>
                                    <span className="code_section__search_line_num">{match.line}</span>
                                    <span className="code_section__search_match_text">
                                        {highlightMatch(match, query, regex)}
                                    </span>
                                </div>
                            </Clickable>
                        ))}
                    </div>
                ))}
            </div>
        </div>
    );
});
