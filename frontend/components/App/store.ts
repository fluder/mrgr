import { reaction, runInAction, when } from "mobx";
import { initComponentStore } from "@/utils/mobx";
import { appStore } from "@/app_store";
import type { Section } from "@/app_store/state";

const MOBILE_QUERY = "(max-width: 768px)";
// The narrowest agent pane at which the composer's row of controls still fits on one line.
export const AGENT_PANE_MIN_PX = 340;

export class AppViewStore {
    authMode: "sign-in" | "sign-up" = "sign-in";
    section: Section = "code";
    isAgentOpen: boolean = false;
    isMobile: boolean = window.matchMedia(MOBILE_QUERY).matches;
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

        const mq = window.matchMedia(MOBILE_QUERY);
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

    setAgentSizes(sizes: number[]) {
        appStore.account.setSizesDraft("ui_agent_sizes", sizes);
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
