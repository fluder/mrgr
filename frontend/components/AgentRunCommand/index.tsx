import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { Clickable } from "@/components/toolkit/Clickable";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { t } from "@/i18n";
import { agentCommandStore, type ContainerEngine } from "./store";
import "@/components/toolkit/MdModeToggle/s.md_mode_toggle.css";
import "./s.agent_run_command.css";

// Published agent image (GHCR, built by .github/workflows/images.yml).
const AGENT_IMAGE = "ghcr.io/fluder/mrgr-agent:latest";
// Shown instead of the account token; fixed length, so the token length does not show.
const TOKEN_MASK = "*****";
const SOCKET_ARG = "-v /var/run/docker.sock:/var/run/docker.sock";
const ENGINES: { value: ContainerEngine; label: string }[] = [
    { value: "docker", label: "Docker" },
    { value: "podman", label: "Podman" },
];

function runCommand(token: string): string {
    return [
        `${agentCommandStore.engine} run -d`,
        "--name mrgr-agent",
        "--restart unless-stopped",
        "--privileged",
        `-e MRGR_API_URL=${appStore.apiUrl}`,
        `-e MRGR_TOKEN=${token}`,
        ...(agentCommandStore.passSocket ? [SOCKET_ARG] : []),
        "-v mrgr_home:/home/mrgr",
        "-v mrgr_workspace:/workspace",
        "-v mrgr_data:/mrgr",
        AGENT_IMAGE,
    ].join(" \\\n  ");
}

// Each word is its own box, so a shown line breaks between words and not after a hyphen; only a
// word longer than the line breaks inside. The closing backslash stays with the last word.
function commandLine(line: string, key: number) {
    const indent = line.length - line.trimStart().length;
    return (
        <span key={key} className="agent_run_command__line">
            {line.slice(0, indent)}
            {line.slice(indent).split(/ (?!\\$)/).map((word, i) => (
                <React.Fragment key={i}>{i > 0 && " "}<span className="agent_run_command__word">{word}</span></React.Fragment>
            ))}
        </span>
    );
}

function selectAll(e: React.MouseEvent | React.FocusEvent) {
    const range = document.createRange();
    range.selectNodeContents(e.currentTarget);
    const selection = window.getSelection();
    selection?.removeAllRanges();
    selection?.addRange(range);
}

const SocketChoice = observer(() => {
    const pass = agentCommandStore.passSocket;
    // Both texts share one cell, so the longer one sets the height and the switch moves nothing.
    const hint = (shown: boolean, text: string) => (
        <span className={"agent_run_command__hint" + (shown ? "" : " agent_run_command__hint--off")}>{text}</span>
    );
    return (
        <div className="agent_run_command__socket">
            <label className="agent_run_command__check">
                <input type="checkbox" checked={pass} onChange={e => agentCommandStore.setPassSocket(e.target.checked)} />
                <span>{t("agent_command_socket")}</span>
            </label>
            <div className="agent_run_command__hints">
                {hint(pass, t("agent_command_socket_on").replace("{engine}", agentCommandStore.engineName))}
                {hint(!pass, t("agent_command_socket_off"))}
            </div>
        </div>
    );
});

// The security sentence under the setup command; it names the socket only while the command passes it.
export const AgentSecurityNote = observer((props: { on: string; off: string; children?: React.ReactNode }) => {
    // Both forms share one cell, so the longer one sets the height and nothing below moves.
    const form = (shown: boolean, text: string) => (
        <span className={"agent_run_command__hint" + (shown ? "" : " agent_run_command__hint--off")}>
            {text}{props.children}
        </span>
    );
    return (
        <div className="agent_run_command__security">
            {form(agentCommandStore.passSocket, props.on)}
            {form(!agentCommandStore.passSocket, props.off)}
        </div>
    );
});

// What the agent's machine needs with the chosen engine; `children` follows it in the same text.
export const AgentMachineNeeds = observer((props: { children: React.ReactNode }) => {
    // Both texts share one cell, so the longer one sets the height and the switch moves nothing.
    const form = (engine: ContainerEngine, text: string) => (
        <span className={"agent_run_command__hint" + (agentCommandStore.engine === engine ? "" : " agent_run_command__hint--off")}>
            {text}<br />{props.children}
        </span>
    );
    return (
        <div className="agent_run_command__needs">
            {form("docker", t("agent_setup_needs_docker"))}
            {form("podman", t("agent_setup_needs_podman"))}
        </div>
    );
});

// A command for the agent's machine with its copy button and the choice of Docker or Podman;
// without `command` it is the one that creates the agent, with the socket checkbox. That one holds
// the account token only in what is copied, never in the page.
export const AgentRunCommand = observer((props: {
    command?: string;
    // A full-width button under the command instead of an icon beside it.
    buttonLabel?: string;
}) => {
    const [copyFailed, setCopyFailed] = React.useState(false);
    const shown = props.command ?? runCommand(TOKEN_MASK);

    return (
        <div className="agent_run_command">
            <div className="md_mode_overlay agent_run_command__engines">
                {ENGINES.map(({ value, label }) => (
                    <Clickable key={value} onClick={() => agentCommandStore.setEngine(value)}>
                        <button
                            className={"md_mode_btn" + (agentCommandStore.engine === value ? " md_mode_btn--active" : "")}
                            aria-pressed={agentCommandStore.engine === value}
                        >
                            {label}
                        </button>
                    </Clickable>
                ))}
            </div>
            {props.command === undefined && <SocketChoice />}
            <div className={"agent_run_command__row" + (props.buttonLabel ? " agent_run_command__row--stacked" : "")}>
                <pre className="agent_run_command__code rr-mask" tabIndex={0} onClick={selectAll} onFocus={selectAll}>
                    {shown.split("\n").map(commandLine)}
                    {/* Keeps the room of the left out line at the end, so nothing below moves. */}
                    {props.command === undefined && !agentCommandStore.passSocket && (
                        <span className="agent_run_command__spare" aria-hidden>{commandLine(`  ${SOCKET_ARG} \\`, 0)}</span>
                    )}
                </pre>
                <CopyButton
                    label={props.buttonLabel}
                    text={() => props.command ?? runCommand(appStore.account.token ?? "")}
                    onResult={ok => setCopyFailed(!ok)}
                />
            </div>
            {copyFailed && <div className="agent_run_command__error" role="alert">{t("setup_agent_copy_failed")}</div>}
        </div>
    );
});
