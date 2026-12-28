import React from "react";
import { createPortal } from "react-dom";
import { observer } from "mobx-react-lite";
import type { Terminal } from "@xterm/xterm";
import { Clickable } from "@/components/toolkit/Clickable";
import { TerminalModal } from "@/components/sections/DeploymentSection/TerminalModal";
import { BrowserStreamModal } from "@/components/sections/DeploymentSection/BrowserStreamModal";
import { HarnessStore } from "@/app_store/agent/Harness.generated";
import { t } from "@/i18n";

const PREVIEW_LEN = 12;
const AUTO_CLOSE_MS = 3000;

// Room of the login browser's picture in this dialog: its body less the browser's toolbar, which is
// put in for the measurement because the browser has not started yet.
export function loginPictureSize(body: HTMLElement): { width: number; height: number } {
    const toolbar = body.appendChild(document.createElement("div"));
    toolbar.className = "proxy_modal__toolbar";
    const size = { width: body.clientWidth, height: body.clientHeight - toolbar.offsetHeight };
    toolbar.remove();
    return size;
}

// Whole buffer as plain text; soft-wrapped rows are joined so long login URLs stay intact.
function bufferText(term: Terminal): string {
    const buf = term.buffer.active;
    const lines: string[] = [];
    for (let i = 0; i < buf.length; i++) {
        const line = buf.getLine(i);
        if (!line) continue;
        const text = line.translateToString(true);
        if (line.isWrapped && lines.length) lines[lines.length - 1] += text;
        else lines.push(text);
    }
    while (lines.length && !lines[lines.length - 1].trim()) lines.pop();
    return lines.join("\n");
}

// Clipboard text for the paste button, re-read on focus and periodically (logins copy codes from
// another tab). null when the browser denies reading without a click; the button then reads on press.
function useClipboardText(enabled: boolean): string | null {
    const [text, setText] = React.useState<string | null>(null);
    React.useEffect(() => {
        if (!enabled || !navigator.clipboard?.readText) return;
        let cancelled = false;
        const read = () => {
            if (!document.hasFocus()) return;
            navigator.clipboard.readText()
                .then(v => { if (!cancelled) setText(v); })
                .catch(() => {});
        };
        read();
        const timer = window.setInterval(read, 1000);
        window.addEventListener("focus", read);
        return () => {
            cancelled = true;
            window.clearInterval(timer);
            window.removeEventListener("focus", read);
        };
    }, [enabled]);
    return text;
}

// Two labels in one cell, so the button is as wide as the longer one whichever shows.
function SwapLabel({ first, labels }: { first: boolean; labels: [string, string] }) {
    return (
        <span className="agent_auth_modal__swap">
            <span className={first ? undefined : "agent_auth_modal__off"}>{labels[0]}</span>
            <span className={first ? "agent_auth_modal__off" : undefined}>{labels[1]}</span>
        </span>
    );
}

// Interactive login for an agent: the harness's PTY (`auth_terminal`) attached to xterm, or the
// streamed browser (`auth_browser`) showing the page the login tried to open.
// Portaled with its own input component so Escape reaches the terminal (TUIs use it) instead of
// closing the settings modal; no click-outside close either, since that would kill the login.
export const AgentAuthModal = observer(function AgentAuthModal(props: { harness: HarnessStore; onClose: () => void; bodyRef: React.Ref<HTMLDivElement> }) {
    const { harness, onClose, bodyRef } = props;
    const terminal = harness.auth_terminal;
    const browser = harness.auth_browser;
    const running = terminal ? terminal.is_alive : harness.status === "authenticating";
    const name = harness.info.name || harness.info.id;

    // Terminal logins (e.g. `copilot login`) open the browser too: show it once it appears, keep the
    // terminal one click away since it may print a code the page asks for.
    const [preferTerminal, setPreferTerminal] = React.useState(false);
    React.useEffect(() => setPreferTerminal(false), [browser?.id]);
    const showBrowser = !!browser && !(terminal && preferTerminal);

    const method = harness.auth_methods.find(m => m.id === harness.auth_method) ?? null;

    // A flow that never showed a terminal or browser (e.g. an agent reading its key from env) has
    // only its outcome to show: close after a moment, unless it failed.
    const seen = React.useRef({ started: false, ui: false });
    if (harness.status === "authenticating") seen.current.started = true;
    if (terminal || browser) seen.current.ui = true;
    const failed = harness.status === "unauthenticated" || harness.status === "error";
    React.useEffect(() => {
        if (!seen.current.started || seen.current.ui || running || failed) return;
        const timer = window.setTimeout(onClose, AUTO_CLOSE_MS);
        return () => window.clearTimeout(timer);
    }, [running, failed]);
    const clipboard = useClipboardText(running);
    // Text last pasted; the button shows "Pasted" until the clipboard holds something else.
    const [pasted, setPasted] = React.useState<string | null>(null);
    const clip = clipboard?.trim() ?? "";
    const isPasted = pasted !== null && (clipboard === null || clip === pasted);

    const paste = async () => {
        if (!terminal && !browser) return;
        let value = clip;
        if (!value) {
            try {
                value = (await navigator.clipboard.readText()).trim();
            } catch {
                return;
            }
        }
        if (!value) return;
        if (showBrowser && browser) {
            // Into the focused field, no Enter: logins usually want a click on their own button.
            await browser.insert_text(value);
            setPasted(value);
            return;
        }
        if (!terminal) return;
        await terminal.send_keys(value);
        // Separate write so TUIs don't fold the Enter into the paste as a newline.
        await new Promise(r => setTimeout(r, 100));
        await terminal.send_keys("\r");
        setPasted(value);
    };

    const termRef = React.useRef<Terminal | null>(null);
    const [copied, setCopied] = React.useState(false);
    React.useEffect(() => {
        if (!copied) return;
        const timer = window.setTimeout(() => setCopied(false), 1500);
        return () => window.clearTimeout(timer);
    }, [copied]);
    const copyAll = () => {
        if (!termRef.current) return;
        navigator.clipboard.writeText(bufferText(termRef.current)).then(() => setCopied(true)).catch(() => {});
    };

    let pasteLabel: string;
    if (isPasted) pasteLabel = t("agents_auth_pasted");
    else if (clip) pasteLabel = t("agents_auth_paste") + ": " + (clip.length > PREVIEW_LEN ? clip.slice(0, PREVIEW_LEN) + "…" : clip);
    else pasteLabel = t("agents_auth_paste");

    let status: string;
    if (running) status = t("agents_auth_running");
    else if (harness.status === "checking") status = t("agents_settings_checking");
    else if (harness.status === "ready") status = t("agents_auth_done");
    else if (terminal) status = t("agents_auth_exited");
    else status = t("agents_auth_failed");

    let body: React.ReactNode;
    if (terminal || browser) {
        body = (
            <>
                {terminal && (
                    <TerminalModal
                        sessionId={terminal.id}
                        session={terminal}
                        isNew
                        isOpen={!showBrowser}
                        label={terminal.name ?? name}
                        onClose={onClose}
                        embedded
                        termRef={termRef}
                    />
                )}
                {browser && (
                    <BrowserStreamModal
                        isOpen={showBrowser}
                        browserSessionId={browser.id}
                        session={browser}
                        whepUrl={browser.whep_url ?? null}
                        url={browser.current_url ?? ""}
                        onClose={onClose}
                    />
                )}
            </>
        );
    } else {
        let outcome: React.ReactNode;
        if (running || harness.status === "checking") outcome = <span className="activity_bar__agents_spinner" />;
        else if (harness.status === "ready") outcome = t("agents_auth_done");
        else outcome = <span className="agent_auth_modal__error">{harness.status_message || t("agents_auth_failed")}</span>;
        body = (
            <>
                {method && (
                    <div className="agent_auth_modal__method">
                        <div className="agent_auth_modal__method_name">{method.name}</div>
                        {method.description && <div>{method.description}</div>}
                    </div>
                )}
                {outcome}
            </>
        );
    }

    return createPortal(
        <div className="activity_bar__dialog_overlay" data-input-component="agent-auth" data-input-focus="move">
            <div className="activity_bar__dialog agent_auth_modal">
                <div className="agent_auth_modal__header">
                    <span className="activity_bar__dialog_title">{t("agents_auth_title").replace("{name}", name)}</span>
                    <span className={"agent_auth_modal__status" + (harness.status === "ready" && !running ? " agent_auth_modal__status--ok" : "")}>
                        {(running || harness.status === "checking") && <span className="activity_bar__agents_spinner" />}
                        {status}
                    </span>
                </div>
                <div ref={bodyRef} className="agent_auth_modal__body">
                    {terminal || browser ? body : <div className="agent_auth_modal__placeholder">{body}</div>}
                </div>
                {/* Every button keeps its slot through all states: one that doesn't apply is only hidden. */}
                <div className="activity_bar__dialog_actions agent_auth_modal__actions">
                    <div className="agent_auth_modal__tools">
                        <Clickable onClick={() => setPreferTerminal(!preferTerminal)}>
                            <button className={"activity_bar__dialog_btn activity_bar__dialog_btn--cancel" + (terminal && browser ? "" : " agent_auth_modal__off")}>
                                <SwapLabel first={showBrowser} labels={[t("agents_auth_show_terminal"), t("agents_auth_show_browser")]} />
                            </button>
                        </Clickable>
                        <Clickable onClick={copyAll}>
                            <button className={"activity_bar__dialog_btn activity_bar__dialog_btn--cancel agent_auth_modal__copy" + (terminal && !showBrowser ? "" : " agent_auth_modal__off")}>
                                <SwapLabel first={copied} labels={[t("agents_auth_copied"), t("agents_auth_copy")]} />
                            </button>
                        </Clickable>
                        <Clickable onClick={paste}>
                            <button className={"activity_bar__dialog_btn activity_bar__dialog_btn--cancel agent_auth_modal__paste" + (running && (terminal || browser) ? "" : " agent_auth_modal__off")} disabled={isPasted} title={clip || undefined}>
                                {pasteLabel}
                            </button>
                        </Clickable>
                    </div>
                    <Clickable onClick={onClose}>
                        <button className={"activity_bar__dialog_btn " + (running ? "activity_bar__dialog_btn--cancel" : "activity_bar__dialog_btn--create")}>
                            <SwapLabel first={running} labels={[t("agents_auth_cancel"), t("agents_auth_close")]} />
                        </button>
                    </Clickable>
                </div>
            </div>
        </div>,
        document.body,
    );
});
