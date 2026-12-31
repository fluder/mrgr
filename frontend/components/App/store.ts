import { reaction, runInAction, when } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import type { Section } from "@/app_store/state";
import { MAIN_MIN_PX, PHONE_QUERY } from "@/utils/panes";


export class AppViewStore {
    authMode: "sign-in" | "sign-up" = "sign-in";
    section: Section = "code";
    isAgentOpen: boolean = false;
    isMobile: boolean = window.matchMedia(PHONE_QUERY).matches;
    isLandscape: boolean = window.matchMedia("(orientation: landscape)").matches;

    constructor() {
        initComponentStore(this);

        when(
            () => appStore.account.settings !== null,
            () => {
                runInAction(() => {
                    this.isAgentOpen = appStore.account.settings!.ui_agent_open;
                });
            }
        );

        reaction(
            () => this.isAgentOpen,
            (open) => appStore.state.setAgentPaneOpen(open),
            { fireImmediately: true },
        );

        // Notification deep link to an agent session: show the agent pane (AgentPane selects the tab).
        reaction(
            () => appStore.state.agentSessionRequest,
            (req) => { if (req && !this.isAgentOpen) this.toggleAgent(); },
        );

        // A team member's chat beside the Team section, in one step: a section switched on its own would
        // close the pane on a phone again.
        reaction(
            () => appStore.state.memberChatRequest,
            (req) => {
                if (!req) return;
                this.section = "team";
                appStore.state.setCurrentSection("team");
                if (!this.isAgentOpen) this.toggleAgent();
            },
        );

        reaction(
            () => appStore.state.agentCloseRequest,
            () => { if (this.isAgentOpen) this.closeAgent(); },
        );

        reaction(
            () => appStore.state.sectionRequest,
            (req) => { if (req) this.setSection(req.section); }
        );

        // When the user navigates via the browser's back/forward buttons or types a
        // hash URL directly, show a file-capable section and collapse the agent on mobile.
        reaction(
            () => appStore.state.fileUrlNavigated,
            () => {
                if (this.section !== "code" && this.section !== "review") {
                    this.setSection("code");
                } else if (this.isMobile && this.isAgentOpen) {
                    this.closeAgent();
                }
            }
        );

        const mq = window.matchMedia(PHONE_QUERY);
        mq.addEventListener("change", (e) => {
            runInAction(() => { this.isMobile = e.matches; });
        });

        const oq = window.matchMedia("(orientation: landscape)");
        oq.addEventListener("change", (e) => {
            runInAction(() => { this.isLandscape = e.matches; });
        });
    }

    // [sections, agent pane]; numbers are pixels.
    get agentSizes(): (number | string)[] {
        const s = appStore.account.sizes("ui_agent_sizes");
        return s && s.length > 0 ? s : ["auto", "340px"];
    }

    // The narrowest the sections are fitted to beside the agent pane: it wins over a saved agent width,
    // so a shrinking window narrows the agent pane before the list. A divider dragged further than that
    // saved narrower sections, and those are kept: the list gave way. In a window too narrow for both,
    // the agent pane keeps its minimum.
    get sectionsMinPx(): number {
        if (this.section === "deploy" || appStore.account.isListClosed) return MAIN_MIN_PX;
        const dragged = appStore.account.sizes("ui_agent_sizes")?.[0] ?? Infinity;
        return Math.min(appStore.account.listWidth + MAIN_MIN_PX, Math.max(MAIN_MIN_PX, dragged));
    }

    // From the divider: width 0 is the closed pane, the same state as the Agent button off.
    dragAgentSizes(sizes: number[]) {
        const open = sizes[1] > 0;
        if (open !== this.isAgentOpen) this.toggleAgent();
        if (open) appStore.account.setSizesDraft("ui_agent_sizes", sizes);
        else appStore.account.dropSizesDraft("ui_agent_sizes");
    }

    setAuthMode(mode: "sign-in" | "sign-up") {
        this.authMode = mode;
    }

    setSection(section: Section) {
        this.section = section;
        appStore.state.setCurrentSection(section);
        if (this.isMobile && this.isAgentOpen) {
            this.closeAgent();
        }
    }

    commitAgentSizes() {
        appStore.account.commitSizesDraft("ui_agent_sizes");
    }

    closeAgent() {
        if (this.isMobile && this.isAgentOpen) {
            appStore.state.popAgentHistoryEntry();
        }
        this.isAgentOpen = false;
        appStore.account.saveSettings({ ui_agent_open: false });
    }

    toggleAgent() {
        this.isAgentOpen = !this.isAgentOpen;
        appStore.account.saveSettings({ ui_agent_open: this.isAgentOpen });
        if (this.isMobile) {
            if (this.isAgentOpen) {
                appStore.state.pushAgentHistoryEntry();
            } else {
                appStore.state.popAgentHistoryEntry();
            }
        }
    }
}
