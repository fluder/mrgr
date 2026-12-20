export interface RecorderConfig {
    /** Full URL batches are POSTed to (same origin as the app unless overridden). */
    url: string;
    /** Minimum interval between recorded scroll events (ms). */
    scrollMs: number;
}

const DEFAULT_PATH = "/replay/ingest/";

/** The recorder is on only when the deployment's config.js enables it. */
export function readRecorderConfig(): RecorderConfig | null {
    const cfg = (window as any).config;
    if (!cfg || cfg.replay_enabled !== true) return null;
    const override = cfg.replay_url ? String(cfg.replay_url) : "";
    return { url: override || location.origin + DEFAULT_PATH, scrollMs: Number(cfg.replay_scroll_ms) || 100 };
}
