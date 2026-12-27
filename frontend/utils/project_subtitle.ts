import { appStore } from "@/app_store";
import type { Project } from "@/app_store/project";
import { t } from "@/i18n";


// What the agent has stored now, while it is connected: the remote of a project may have been set, changed or removed since it was made.
function storedRemote(project: Project) {
    return project.repo_url && appStore.agent.isConnected ? appStore.managedRemotes.byUrl[project.repo_url] : undefined;
}

// Without the agent's answer: a project made empty has no remote repository, its address (mrgr://) is made up by the agent.
export function hasNoRemote(project: Project): boolean {
    const stored = storedRemote(project);
    return stored ? !stored.remote_url : !!project.repo_url?.startsWith("mrgr://");
}

// Second line of a project in lists. Without a remote the creation date stands there (never the made-up address), without the time so that it fits a phone.
export function projectSubtitle(project: Project): string {
    if (!hasNoRemote(project)) return storedRemote(project)?.remote_url || project.repo_url || project.relative_path || "";
    // Synced rows carry Unix seconds, a row not yet synced the ISO string it was made with.
    const stamp = project.created_at as string | number;
    const created = new Date(typeof stamp === "number" ? stamp * 1000 : stamp);
    if (isNaN(created.getTime())) return "";
    const locale = { en: "en", pl: "pl", ua: "uk" }[appStore.settings.currentSettings?.language ?? "en"];
    return t("project_created_at").replace("{when}",
        created.toLocaleDateString(locale, { dateStyle: "medium" }));
}

// As the agent shows a stored remote: the login and the query of a URL are never displayed.
function displayAddress(url: string): string {
    if (!url.includes("://")) return url;
    const [base, ...query] = url.split("?");
    return base.replace(/^([a-z][a-z0-9+.-]*:\/\/)[^/\s]+@/i, "$1***@") + (query.length ? "?***" : "");
}

// What the "Remove from dashboard" confirmation says. A kept repository is found by the address the
// project was made with, so cloning a later remote makes a new copy instead of bringing this one back.
export function removeMessage(project: Project): string {
    if (hasNoRemote(project)) return t("dashboard_remove_confirm_no_remote");
    const first = project.repo_url ?? "";
    const remote = storedRemote(project)?.remote_url;
    const key = !remote || remote === displayAddress(first) ? "dashboard_remove_confirm"
        // The made-up address of a project started empty is nothing the user could clone.
        : first.startsWith("mrgr://") ? "dashboard_remove_confirm_connected" : "dashboard_remove_confirm_moved";
    return t(key)
        .replace("{name}", () => project.name)
        .replace("{first}", () => displayAddress(first))
        .replace("{remote}", () => remote ?? "");
}
