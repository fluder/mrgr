import { appStore } from "@/app_store";
import {
    ManagedRepositorySessionStore,
    PhysicalRepositoryStore,
    SandboxContainerStore,
    TechDebtContextStore,
} from "@/app_store/agent";

/** Tech debt context of the session's active container (paths are relative to
 * its root, same as the code/review tab paths), or null when there's none. */
export function activeTechDebt(): TechDebtContextStore | null {
    const c = appStore.agent?.session?.container;
    if (c instanceof PhysicalRepositoryStore || c instanceof ManagedRepositorySessionStore) return c.workspace?.tech_debt ?? null;
    if (c instanceof SandboxContainerStore) return c.tech_debt ?? null;
    return null;
}
