import React, { useEffect, useState } from "react";
import { Dialog } from "@/components/toolkit/Dialog";
import type { CodeSearchContextStore } from "@/app_store/agent/CodeSearchContext.generated";
import { t } from "@/i18n";

// Shapes of agent.shared.types.language_server (the generated RPC method returns `any`).
interface Attempt {
    started_at: string; command: string[]; cwd: string; ready_at: string | null; ended_at: string | null;
    end: string | null; stderr: string; stderr_truncated: boolean; messages: string; messages_truncated: boolean;
    stdout?: string; stdout_truncated?: boolean;
}
interface ServerLog {
    server_id: string; name: string; status: string; error: string | null; version: string | null;
    install_log: string; attempts: Attempt[];
}

// body undefined: no text block; label: what the block is (e.g. "stderr").
type Section = { title: string; lines: string[]; body?: string; label?: string; cut?: boolean };

// Newest first: the starts in this project (stderr, other stdout output, the server's log messages), then the install
// output.
function sections(log: ServerLog): Section[] {
    const out: Section[] = log.attempts.flatMap(a => [{
        title: `${t("code_search_lsp_log_attempt")} ${a.started_at}`,
        lines: [
            `${t("code_search_lsp_log_command")}: ${a.command.join(" ")}`,
            `${t("code_search_lsp_log_cwd")}: ${a.cwd}`,
            ...(a.ready_at ? [`${t("code_search_lsp_log_ready")}: ${a.ready_at}`] : []),
            ...(a.end ? [`${t("code_search_lsp_log_ended")}: ${a.end}${a.ended_at ? ` (${a.ended_at})` : ""}`] : []),
        ],
        body: a.stderr,
        label: t("code_search_lsp_log_stderr"),
        cut: a.stderr_truncated,
    }, ...(a.stdout ? [{
        title: `${t("code_search_lsp_log_stdout")} (${a.started_at})`,
        lines: [],
        body: a.stdout,
        cut: a.stdout_truncated,
    }] : []), ...(a.messages ? [{
        title: `${t("code_search_lsp_log_messages")} (${a.started_at})`,
        lines: [],
        body: a.messages,
        cut: a.messages_truncated,
    }] : [])]);
    if (log.attempts.length === 0) out.push({ title: t("code_search_lsp_log_attempt"), lines: [t("code_search_lsp_log_no_attempts")] });
    out.push({ title: t("code_search_lsp_log_install") + (log.version ? ` ${log.version}` : ""), lines: [], body: log.install_log });
    return out;
}

function summary(log: ServerLog): string {
    return `${log.name || log.server_id}: ${t(`code_search_lsp_${log.status}` as any)}${log.error ? `: ${log.error}` : ""}`;
}

function asText(log: ServerLog): string {
    const parts = [summary(log)];
    for (const s of sections(log)) {
        parts.push(`== ${s.title} ==`, ...s.lines);
        if (s.body !== undefined) {
            if (s.label) parts.push(`${s.label}:`);
            if (s.cut) parts.push(t("code_search_lsp_log_stderr_cut"));
            parts.push(s.body || t("code_search_lsp_log_empty"));
        }
    }
    return parts.join("\n") + "\n";
}

// Full log of one language server of the project, fetched when opened (it is not in the synced state).
export function ServerLogDialog({ codeSearch, serverId, name, onClose }: {
    codeSearch: CodeSearchContextStore; serverId: string; name: string; onClose: () => void;
}) {
    const [log, setLog] = useState<ServerLog | null>(null);
    const [error, setError] = useState<string | null>(null);
    const [copied, setCopied] = useState(false);
    useEffect(() => {
        let live = true;
        codeSearch.server_log(serverId)
            .then((l: ServerLog) => { if (live) setLog(l); })
            .catch((e: any) => { if (live) setError(e?.message ?? String(e)); });
        return () => { live = false; };
    }, [codeSearch, serverId]);
    const copy = () => {
        if (!log) return;
        navigator.clipboard.writeText(asText(log)).then(() => {
            setCopied(true);
            window.setTimeout(() => setCopied(false), 1500);
        }).catch(() => {});
    };
    return (
        <Dialog title={t("code_search_lsp_log_title").replace("{name}", name)} onClose={onClose} wide>
            <div className="code_section__lsp_log">
                {!log && !error && <div className="code_section__lsp_log_note">{t("code_search_lsp_log_loading")}</div>}
                {error && <div className="code_section__lsp_log_error">{t("code_search_lsp_log_load_failed")}: {error}</div>}
                {log && (
                    <>
                        <div className="code_section__lsp_log_bar">
                            <span className="code_section__lsp_log_summary">{summary(log)}</span>
                            <button className="code_section__lsp_retry" onClick={copy}>
                                {t(copied ? "code_search_lsp_log_copied" : "code_search_lsp_log_copy_all")}
                            </button>
                        </div>
                        <div className="code_section__lsp_log_scroll">
                            {sections(log).map((s, i) => (
                                <div key={i} className="code_section__lsp_log_section">
                                    <div className="code_section__lsp_log_head">{s.title}</div>
                                    {s.lines.map((l, j) => <div key={j} className="code_section__lsp_log_line">{l}</div>)}
                                    {s.label && s.body !== undefined && <div className="code_section__lsp_log_line">{s.label}:</div>}
                                    {s.body !== undefined && (
                                        <pre className="code_section__lsp_log_pre">
                                            {s.cut ? t("code_search_lsp_log_stderr_cut") + "\n" : ""}
                                            {s.body || t("code_search_lsp_log_empty")}
                                        </pre>
                                    )}
                                </div>
                            ))}
                        </div>
                    </>
                )}
            </div>
        </Dialog>
    );
}
