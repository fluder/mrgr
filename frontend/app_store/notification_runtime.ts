import { reaction, runInAction, when, observable } from "mobx";
import { ManagedRepositorySessionStore } from "@/app_store/agent";
import { parseDeepLink } from "@/app_store/notification";

// Page visibility/focus as observables (presence).
const page = observable({ visible: !document.hidden, focused: document.hasFocus() });
const syncPage = () => runInAction(() => { page.visible = !document.hidden; page.focused = document.hasFocus(); });
document.addEventListener("visibilitychange", syncPage);
window.addEventListener("focus", syncPage);
window.addEventListener("blur", syncPage);

/**
 * Wires notifications into the app:
 * - presence: tells the backend what this tab shows (agent session, section, visible, focused); it is
 *   forwarded to the notifications service, which skips push for what the user is looking at and marks that read;
 * - deep links: `/?project=..&agent_session=..&section=..` (page load, toast/bell, service worker).
 */
// Presence is re-sent this often even when nothing changed: the notifications service ignores a
// presence older than 10 min (its backend replica may have died without reporting the tab gone).
const PRESENCE_HEARTBEAT_MS = 4 * 60 * 1000;

export function startNotificationRuntime(root: any) {
    const presence = () => ({
        project_id: root.project.selectedProjectId,
        agent_session_id: root.state.activeAgentSessionId,
        section: root.state.currentSection,
        agent_open: root.state.isAgentPaneOpen,
        visible: page.visible,
        focused: page.focused,
    });
    setInterval(() => {
        if (root.agent.isConnected) root.agent.request({ type: "presence", ...presence() }).catch(() => {});
    }, PRESENCE_HEARTBEAT_MS);

    reaction(
        () => ({ connected: root.agent.isConnected, ...presence() }),
        (p) => {
            if (!p.connected) return;
            const { connected, ...payload } = p;
            root.agent.request({ type: "presence", ...payload }).catch(() => {});
        },
        { fireImmediately: true, delay: 300, equals: (a: any, b: any) => JSON.stringify(a) === JSON.stringify(b) },
    );

    // Re-register this device's subscription once signed in (backend may have pruned it).
    reaction(() => root.account.token, (token) => { if (token) root.notification.refreshPushState(); }, { fireImmediately: true });

    const initial = parseDeepLink(window.location.href);
    if (initial) root.state.requestDeepLink(initial);

    reaction(
        () => root.state.deepLinkRequest,
        (link) => { if (link) openDeepLink(root, link).catch(e => console.warn("deep link failed", e)); },
        { fireImmediately: true },
    );
}

async function openDeepLink(root: any, link: { project: string | null; agentSession: string | null; section: string | null }) {
    // Drop the query so a reload doesn't repeat it (keeps the file hash).
    if (window.location.search) {
        history.replaceState(history.state, "", window.location.pathname + window.location.hash);
    }
    if (link.project) {
        await when(() => root.agent.isConnected && !!root.project.repository.get(link.project));
        if (root.project.selectedProjectId !== link.project) {
            await root.project.selectProject(link.project);
        }
        await when(() => root.project.selectedProjectId === link.project, { timeout: 60_000 });
    }
    if (link.agentSession) {
        await when(() => (root.agent.session?.project?.agent_sessions ?? []).some((s: any) => s.id === link.agentSession), { timeout: 30_000 });
        const session = root.agent.session.project.agent_sessions.find((s: any) => s.id === link.agentSession);
        const c = root.agent.session.container;
        if (session?.workspace && c instanceof ManagedRepositorySessionStore && c.workspace?.name !== session.workspace) {
            await root.state.trackRepoAction(() => c.select_branch(session.workspace));
        }
    }
    runInAction(() => {
        if (link.section === "review") {
            root.state.reviewModeRequest = "agent";
            root.state.requestSection("review");
        } else if (link.agentSession) {
            root.state.requestAgentSession(link.agentSession);
        }
        root.state.deepLinkRequest = null;
    });
}
