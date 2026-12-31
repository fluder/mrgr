import type { ContextRefType } from "@/app_store/agent/ContextRefType.generated";
import type { IconName } from "@/components/toolkit/Icon";

// Everything the user can share with the agent as context. "file" travels as a path list;
// the other kinds travel as refs and must exist in the generated backend type.
export type ContextKind = "file" | "task" | ContextRefType;

// Compile-time list of what the backend accepts as a ref: a new generated type breaks this
// object until the kind is handled here.
const BACKEND_REF_KINDS: Record<ContextRefType, true> = { terminal: true, browser: true, service: true, task: true };

export function isBackendRefKind(kind: string): kind is ContextRefType {
    return Object.prototype.hasOwnProperty.call(BACKEND_REF_KINDS, kind);
}

// A kind can be shared once the backend knows it (file is always known).
export function isShareableKind(kind: ContextKind): boolean {
    return kind === "file" || isBackendRefKind(kind);
}

interface KindInfo {
    icon: IconName;
    // Tooltip text of a chip.
    title: (ref: { id: string; env?: string | null }) => string;
}

const KINDS: Record<ContextKind, KindInfo> = {
    file: { icon: "at", title: ref => ref.id },
    task: { icon: "hash", title: ref => `task ${ref.id}` },
    terminal: { icon: "terminal", title: ref => `terminal ${ref.id}` },
    browser: { icon: "browser", title: ref => `browser ${ref.id}` },
    service: { icon: "service", title: ref => `service ${ref.id}${ref.env ? ` (${ref.env})` : ""}` },
};

export const kindInfo = (kind: ContextKind): KindInfo => KINDS[kind];

// Order of chips in the row.
export const KIND_ORDER: ContextKind[] = ["file", "task", "terminal", "browser", "service"];
