export const createLogger = (prefix: string) =>
    (...args: any[]) => console.log(`[${prefix}]`, ...args);

// Logger that prints only while localStorage key `debug:<prefix>` is "1" (read on every call, so no reload is needed).
// For high-rate messages that would otherwise flood the console.
export const createDebugLogger = (prefix: string) => {
    const key = `debug:${prefix}`;
    return (...args: any[]) => {
        let enabled = false;
        try { enabled = localStorage.getItem(key) === "1"; } catch { /* storage unavailable */ }
        if (enabled) console.log(`[${prefix}]`, ...args);
    };
};
