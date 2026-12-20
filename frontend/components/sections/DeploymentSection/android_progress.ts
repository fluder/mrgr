import { t } from "@/i18n";
import type { TranslationKey } from "@/i18n";
import type { AndroidSessionStore } from "@/app_store/agent/AndroidSession.generated";

export interface AndroidProgress {
    // Current action text, or null when the step is unknown (caller falls back to status_message).
    stepText: string | null;
    // Download only: 0..1, or null when the total size is unknown.
    fraction: number | null;
    // Download only: "42% · 630 / 1480 MB" or "630 MB"; null when not downloading.
    sizeText: string | null;
    downloading: boolean;
}

const STEP_KEYS: Record<string, TranslationKey> = {
    display: "android_step_display",
    download: "android_step_download",
    unpack: "android_step_unpack",
    launch: "android_step_launch",
    boot: "android_step_boot",
    settle: "android_step_settle",
};

const TARGET_KEYS: Record<string, TranslationKey> = {
    "emulator": "android_target_emulator",
    "platform-tools": "android_target_platform_tools",
    "system-image": "android_target_system_image",
};

const MB = 1024 * 1024;

function mb(bytes: number): string {
    return String(Math.round(bytes / MB));
}

export function androidProgress(session: AndroidSessionStore | null): AndroidProgress {
    const step = session?.step ?? null;
    const none: AndroidProgress = { stepText: null, fraction: null, sizeText: null, downloading: false };
    if (!session || !step || !(step in STEP_KEYS)) return none;
    const targetKey = session.step_target ? TARGET_KEYS[session.step_target] : undefined;
    const stepText = t(STEP_KEYS[step]).replace("{target}", targetKey ? t(targetKey) : "");
    const done = session.download_done;
    const total = session.download_total;
    if (step !== "download" || done === null || done === undefined) {
        // "download" before the first byte count (reading the repository): bar without size, unknown total.
        return { ...none, stepText, downloading: step === "download" };
    }
    if (total && total > 0) {
        const fraction = Math.min(1, done / total);
        return {
            stepText,
            fraction,
            sizeText: `${Math.round(fraction * 100)}% · ${mb(done)} / ${mb(total)} MB`,
            downloading: true,
        };
    }
    return { stepText, fraction: null, sizeText: `${mb(done)} MB`, downloading: true };
}
