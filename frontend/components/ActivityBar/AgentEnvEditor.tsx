import React from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { useUnsavedChanges } from "@/components/toolkit/UnsavedGuard";
import { TextInput } from "@/components/toolkit/TextInput";
import { HarnessStore } from "@/app_store/agent/Harness.generated";
import { t } from "@/i18n";

const ENV_NAME = /^[A-Za-z_][A-Za-z0-9_]*$/;

const toText = (env: Record<string, string>) => Object.entries(env).map(([k, v]) => `${k}=${v}`).join("\n");

// `.env`-style: one NAME=value per line; blank lines and # comments are ignored.
function parse(text: string): { env: Record<string, string>; badLines: number[] } {
    const env: Record<string, string> = {};
    const badLines: number[] = [];
    text.split("\n").forEach((raw, i) => {
        const line = raw.trim();
        if (!line || line.startsWith("#")) return;
        const eq = line.indexOf("=");
        const name = (eq < 0 ? line : line.slice(0, eq)).trim();
        if (eq < 0 || !ENV_NAME.test(name)) {
            badLines.push(i + 1);
            return;
        }
        env[name] = line.slice(eq + 1).trim();
    });
    return { env, badLines };
}

export const AgentEnvEditor = observer(function AgentEnvEditor(props: {
    harness: HarnessStore;
    // Add these variables (empty) if missing and put the cursor on the first one's value; a new object re-applies.
    prefill?: { vars: string[] } | null;
}) {
    const { harness, prefill } = props;
    const [text, setText] = React.useState(() => toText(harness.env));
    const [dirty, setDirty] = React.useState(false);
    const [saving, setSaving] = React.useState(false);
    const [error, setError] = React.useState<string | null>(null);
    const [typeAt, setTypeAt] = React.useState<{ select: [number, number] } | null>(null);

    // Follow server changes until the user starts editing (patches may mutate env in place, so compare text).
    const serverText = toText(harness.env);
    React.useEffect(() => {
        if (!dirty) setText(serverText);
    }, [serverText, dirty]);
    useUnsavedChanges(dirty && text !== serverText);

    const { env: parsed, badLines } = parse(text);
    const suggestions = harness.info.env_vars.filter(v => !(v.name in parsed));

    const edit = (value: string) => {
        setText(value);
        setDirty(true);
        setError(null);
    };

    const addVar = (name: string) => {
        const sep = text && !text.endsWith("\n") ? "\n" : "";
        edit(`${text}${sep}${name}=`);
    };

    React.useEffect(() => {
        const missing = (prefill?.vars ?? []).filter(name => !(name in parsed));
        const sep = text && !text.endsWith("\n") ? "\n" : "";
        const next = missing.length ? text + sep + missing.map(name => `${name}=`).join("\n") : text;
        if (missing.length) edit(next);
        // A value already there (the mask of a saved one) is selected, so typing or pasting replaces it.
        const lines = next.split("\n");
        const at = lines.findIndex(line => line.split("=")[0].trim() === prefill?.vars[0]);
        if (at < 0) return;
        const lineStart = lines.slice(0, at).reduce((sum, line) => sum + line.length + 1, 0);
        setTypeAt({ select: [lineStart + lines[at].indexOf("=") + 1, lineStart + lines[at].length] });
    }, [prefill]);

    const save = async () => {
        if (badLines.length) return;
        setSaving(true);
        setError(null);
        try {
            // Secrets come back masked; an unchanged mask is a no-op server-side.
            for (const [name, value] of Object.entries(parsed)) {
                if (harness.env[name] !== value) await harness.set_env(name, value);
            }
            for (const name of Object.keys(harness.env)) {
                if (!(name in parsed)) await harness.delete_env(name);
            }
            setDirty(false);
        } catch (e: any) {
            setError(e?.message ?? String(e));
        } finally {
            setSaving(false);
        }
    };

    const reset = () => {
        setText(serverText);
        setDirty(false);
        setError(null);
    };

    return (
        <div className="activity_bar__agents_env">
            <TextInput
                className="activity_bar__agents_env_input"
                isTextArea
                value={text}
                onChange={edit}
                keyboardRequest={typeAt}
                placeholder={t("agents_env_placeholder")}
            />
            {suggestions.length > 0 && (
                <div className="activity_bar__agents_env_suggestions">
                    {suggestions.map(v => (
                        <Clickable key={v.name} onClick={() => addVar(v.name)}>
                            <button
                                className={"activity_bar__agents_env_chip" + (v.sufficient ? " activity_bar__agents_env_chip--sufficient" : "")}
                                title={[v.kind, v.description].filter(Boolean).join(" — ")}
                            >
                                + {v.name}
                            </button>
                        </Clickable>
                    ))}
                </div>
            )}
            {badLines.length > 0 && (
                <div className="activity_bar__agents_error">
                    {t("agents_env_bad_lines").replace("{lines}", badLines.join(", "))}
                </div>
            )}
            {error && <div className="activity_bar__agents_error">{error}</div>}
            {dirty && (
                <div className="activity_bar__agents_env_actions">
                    <Clickable onClick={reset}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--cancel" disabled={saving}>
                            {t("agents_env_reset")}
                        </button>
                    </Clickable>
                    <Clickable onClick={save}>
                        <button className="activity_bar__dialog_btn activity_bar__dialog_btn--create" disabled={saving || badLines.length > 0}>
                            {saving ? t("agents_env_saving") : t("agents_env_save")}
                        </button>
                    </Clickable>
                </div>
            )}
        </div>
    );
});
