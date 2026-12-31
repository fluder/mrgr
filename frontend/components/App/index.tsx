import { RepositorySettingsDialog } from "@/components/RepositorySettingsDialog";
import React, { useEffect, useRef } from "react";
import { container } from "@/utils/mobx";
import "./s.app.css";
import { appStore } from "@/app_store";
import { t } from "@/i18n";
import { SignInSection } from "@/components/sections/SignInSection";
import { SignUpSection } from "@/components/sections/SignUpSection";
import { ActivityBar } from "@/components/ActivityBar";
import { CodeSection } from "@/components/sections/CodeSection";
import { DashboardSection } from "@/components/sections/DashboardSection";
import { ReviewSection } from "@/components/sections/ReviewSection";
import { DeploymentSection } from "@/components/sections/DeploymentSection";
import { TeamSection } from "@/components/sections/TeamSection";
import { AgentPane } from "@/components/AgentPane";
import { Split, SplitPane } from "@/components/toolkit/Split";
import { useSwipe } from "@/utils/swipe";
import { useAction, useInputManager } from "@/components/toolkit/InputProvider";
import { AGENT_PANE_MIN_PX, MAIN_MIN_PX } from "@/utils/panes";
import { AppViewStore } from "./store";
import { LoadingOverlay } from "@/components/LoadingOverlay";
import { AgentSetup } from "@/components/AgentSetup";
import { SetupWizard } from "@/components/SetupWizard";
import type { Section } from "@/app_store/state";

const SECTION_SCOPES: Partial<Record<Section, string>> = { code: "codesection", review: "reviewsection" };

export const App = container((props: {
    store: AppViewStore
}) => {
    const store = props.store;

    useEffect(() => {
        const vv = window.visualViewport;
        if (!vv) return;
        const update = () => document.documentElement.style.setProperty("--app-height", `${vv.height}px`);
        update();
        vv.addEventListener("resize", update);
        return () => vv.removeEventListener("resize", update);
    }, []);

    useEffect(() => {
        const handleContextMenu = (e: MouseEvent) => { e.preventDefault(); };
        document.addEventListener("contextmenu", handleContextMenu);
        return () => document.removeEventListener("contextmenu", handleContextMenu);
    }, []);

    // Section hotkeys follow the visible section when the last click or focus points at none, or at a hidden one.
    const inputManager = useInputManager();
    useEffect(() => {
        inputManager?.setScopeResolver(stack => {
            if (stack.length && !Object.values(SECTION_SCOPES).includes(stack[0])) return stack;
            const visible = SECTION_SCOPES[store.section];
            if (stack[0] === visible) return stack;
            return visible ? [visible] : [];
        });
    }, [inputManager, store]);

    useAction('app', 'go-to-code-and-search', () => { store.setSection("code"); appStore.state.openSearch(); }, [store]);
    useAction('app', 'toggle-agent', () => store.toggleAgent(), [store]);

    // Swipe order on mobile; Team only when the project has a team.
    const SECTIONS: Section[] = appStore.agent.team ? ["code", "review", "deploy", "team"] : ["code", "review", "deploy"];
    const swipeNav = useRef(false);
    const swipeHandlers = useSwipe(
        () => {
            if (store.isAgentOpen) return;
            const idx = SECTIONS.indexOf(store.section);
            if (idx < SECTIONS.length - 1) { swipeNav.current = true; store.setSection(SECTIONS[idx + 1]); }
        },
        () => {
            if (store.isAgentOpen) return;
            const idx = SECTIONS.indexOf(store.section);
            if (idx > 0) { swipeNav.current = true; store.setSection(SECTIONS[idx - 1]); }
        },
        () => {
            if (store.isAgentOpen && store.isMobile && store.isLandscape) store.closeAgent();
        }
    );

    if (appStore.isRefreshing) {
        return <div className="app__loading"><span className="app__loading_spinner" /></div>;
    }

    if (!appStore.account.isAuthenticated) {
        return (
            <div className="auth_section">
                <div className="auth_section__tabs">
                    <button
                        className={"auth_section__tab" + (store.authMode === "sign-in" ? " active" : "")}
                        onClick={() => store.setAuthMode("sign-in")}
                    >{t("app_sign_in_tab")}</button>
                    <button
                        className={"auth_section__tab" + (store.authMode === "sign-up" ? " active" : "")}
                        onClick={() => store.setAuthMode("sign-up")}
                    >{t("app_sign_up_tab")}</button>
                </div>
                {store.authMode === "sign-in" ? <SignInSection /> : <SignUpSection />}
            </div>
        );
    }

    if (!appStore.isInitialized) {
        return <div className="app__loading"><span className="app__loading_spinner" /></div>;
    }

    const hasProject = !!appStore.project.selectedProjectId;

    // Nothing is shown in place of the Projects page until it is known whether there is an agent.
    if (!hasProject && appStore.agent.agentState === "unknown") {
        return <div className="app__loading"><span className="app__loading_spinner" /></div>;
    }
    const isAgentAway = appStore.agent.isAgentAway;
    // An open project stays mounted under the agent screen, so nothing typed in it is lost.
    const agentScreen = isAgentAway && <div className="app__agent_setup"><AgentSetup /></div>;
    const loading = !isAgentAway && (appStore.project.isSelectingProject || !appStore.agent.isConnected) && <LoadingOverlay />;
    const appClass = `app${loading ? " app--loading" : ""}`;

    const activityBar = (
        <ActivityBar
            section={store.section}
            onSectionChange={(s: Section) => { swipeNav.current = false; store.setSection(s); }}
            isAgentOpen={store.isAgentOpen}
            onAgentToggle={() => store.toggleAgent()}
            name="activity_bar"
        />
    );

    if (!hasProject) {
        return (
            <div className={appStore.project.isSelectingProject && !isAgentAway ? "app app--loading" : "app"}>
                {activityBar}
                <main className="app__content">
                    {isAgentAway ? <AgentSetup /> : <DashboardSection />}
                </main>
                {!isAgentAway && appStore.project.isSelectingProject && <LoadingOverlay />}
            </div>
        );
    }

    const activeIdx = SECTIONS.indexOf(store.section);
    const sections = (
        <div
            className={"app__sections" + (store.isMobile ? " app__sections--slide" : "")}
            data-animated={store.isMobile && swipeNav.current}
            style={store.isMobile ? { "--active-index": activeIdx } as React.CSSProperties : undefined}
        >
            <div className="app__section" data-active={store.section === "code"} style={store.isMobile ? { "--section-index": 0 } as React.CSSProperties : undefined}>
                <CodeSection name="code" />
            </div>
            <div className="app__section" data-active={store.section === "review"} style={store.isMobile ? { "--section-index": 1 } as React.CSSProperties : undefined}>
                <ReviewSection name="review" />
            </div>
            <div className="app__section" data-active={store.section === "deploy"} style={store.isMobile ? { "--section-index": 2 } as React.CSSProperties : undefined}>
                <DeploymentSection name="deploy" />
            </div>
            <div className="app__section" data-active={store.section === "team"} style={store.isMobile ? { "--section-index": 3 } as React.CSSProperties : undefined}>
                <TeamSection name="team" />
            </div>
        </div>
    );

    const agentPane = <AgentPane name="agent" />;

    if (store.isMobile) {
        return (
            <div className={appClass}>
                {activityBar}
                <main className="app__content" {...swipeHandlers}>
                    {sections}
                    <div className="app__mobile_agent" data-visible={store.isAgentOpen}>
                        {agentPane}
                    </div>
                    {agentScreen}
                    <RepositorySettingsDialog />
                </main>
                {!isAgentAway && <SetupWizard />}
                {loading}
            </div>
        );
    }

    return (
        <div className={appClass} data-agent-open={store.isAgentOpen}>
            {activityBar}
            <main className="app__content">
                <Split
                    className="app__agent_split"
                    split="vertical"
                    sizes={store.isAgentOpen ? store.agentSizes : ['100%', 0]}
                    onChange={(sizes: number[]) => store.dragAgentSizes(sizes)}
                    onDragEnd={() => store.commitAgentSizes()}
                >
                    <SplitPane minSize={store.sectionsMinPx} dragMinSize={MAIN_MIN_PX}>{sections}</SplitPane>
                    <SplitPane minSize={AGENT_PANE_MIN_PX} collapsible>{agentPane}</SplitPane>
                </Split>
                {agentScreen}
                <RepositorySettingsDialog />
            </main>
            {!isAgentAway && <SetupWizard />}
            {loading}
        </div>
    );
}, AppViewStore);
