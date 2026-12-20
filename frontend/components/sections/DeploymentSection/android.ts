import type { AndroidSessionStore } from "@/app_store/agent/AndroidSession.generated";

export type { AndroidSessionStore as AndroidSession };

// Tab/toolbar label: the emulator's name, prefixed with its agent session when an agent started it.
export function androidTabLabel(session: AndroidSessionStore | null): string {
    if (!session) return "Starting…";
    const name = session.name || "Android";
    return session.attached_label ? `${session.attached_label} · ${name}` : name;
}
