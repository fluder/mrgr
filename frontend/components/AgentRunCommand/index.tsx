import React from "react";
import { observer } from "mobx-react-lite";
import { appStore } from "@/app_store";
import { CopyButton } from "@/components/toolkit/CopyButton";
import { t } from "@/i18n";
import "./s.agent_run_command.css";

// Published agent image (GHCR, built by .github/workflows/images.yml).
const AGENT_IMAGE = "ghcr.io/fluder/mrgr-agent:latest";
// Shown instead of the account token; fixed length, so the token length does not show.
const TOKEN_MASK = "*****";

function runCommand(token: string): string {
    return [
        "docker run -d",
        "--name mrgr-agent",
        "--restart unless-stopped",
        "--privileged",
        `-e MRGR_API_URL=${appStore.apiUrl}`,
        `-e MRGR_TOKEN=${token}`,
        "-v /var/run/docker.sock:/var/run/docker.sock",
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

// A command for the agent's machine with its copy button; without `command` it is the one that
// starts the agent. That one holds the account token only in what is copied, never in the page.
export const AgentRunCommand = observer((props: {
    command?: string;
    // A full-width button under the command instead of an icon beside it.
    buttonLabel?: string;
}) => {
    const [copyFailed, setCopyFailed] = React.useState(false);
    const shown = props.command ?? runCommand(TOKEN_MASK);

    return (
        <div className="agent_run_command">
            <div className={"agent_run_command__row" + (props.buttonLabel ? " agent_run_command__row--stacked" : "")}>
                <pre className="agent_run_command__code rr-mask" tabIndex={0} onClick={selectAll} onFocus={selectAll}>
                    {shown.split("\n").map(commandLine)}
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
