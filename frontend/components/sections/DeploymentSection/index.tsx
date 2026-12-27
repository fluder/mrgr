import React, { useEffect, useRef, useState } from "react";
import { VList, VListHandle } from "virtua";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { DeploymentSectionStore, DeploymentService, BrowserSession, TerminalSession, SubTab, agentSessionLabel, shownAddress } from "./store";
import { useInputEvent } from "@/components/toolkit/InputProvider";
import { BrowserStreamModal } from "./BrowserStreamModal";
import { AndroidPanel } from "./c.AndroidPanel";
import { TerminalModal } from "./TerminalModal";
import { ConfigureDeploymentEnvModal } from "@/components/ConfigureDeploymentEnvModal";
import { TextInput } from "@/components/toolkit/TextInput";
import { Icon } from "@/components/toolkit/Icon";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { Accordion, AccordionItem } from "@/components/toolkit/Accordion";
import { ConfirmDialog } from "@/components/toolkit/ConfirmDialog";
import { Split, SplitPane } from "@/components/toolkit/Split";
import { t } from "@/i18n";
import { BootstrapDialogs } from "./c.BootstrapDialogs";
import { ansiToHtml } from "@/utils/ansi";
import { SWIPE_GUARD_CLASS } from "@/utils/swipe";
import { TabList, TAB_ACTIVE_ATTR, TAB_REORDER_ATTR, TAB_STICKY_END_ATTR } from "@/components/toolkit/Tabs/c.TabList";
import "./s.deploy_section.css";

const SUB_TABS: Array<{ key: SubTab; label: string }> = [
    { key: "services", label: "Services" },
    { key: "browser", label: "Browser" },
    { key: "android", label: "Android" },
    { key: "terminal", label: "Terminal" },
];

// Log pane is virtualized (virtua) so only on-screen lines mount —
// otherwise server-side scrollback rotation splices the array and React
// re-patches every row's innerHTML on each new line. The first and last rows
// carry the top/bottom breathing room the old padding used to.
const LOG_SPACER_PX = 8;
// Render this many px of extra rows above/below the viewport so scrolling
// reveals nearby lines instantly instead of flashing blank, without mounting
// the whole scrollback.
const LOG_OVERSCAN_PX = 800;
// Within this distance of the end counts as "at the bottom" (> the spacer).
const LOG_BOTTOM_EPS_PX = 16;
// Sentinel row appended while deploying to render the blinking cursor.
const CURSOR_ROW = Symbol("cursor");

function ServiceIcon({ name }: { name: string }) {
    const lower = name.toLowerCase();
    if (lower.includes("proxy")) {
        return (
            <svg style={{ width: "1.375rem", height: "1.375rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                <circle cx="12" cy="12" r="10"/>
                <line x1="2" y1="12" x2="22" y2="12"/>
                <path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"/>
            </svg>
        );
    }
    if (lower.includes("backend") || lower.includes("api") || lower.includes("server")) {
        return (
            <svg style={{ width: "1.375rem", height: "1.375rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                <rect x="2" y="2" width="20" height="8" rx="2" ry="2"/>
                <rect x="2" y="14" width="20" height="8" rx="2" ry="2"/>
                <line x1="6" y1="6" x2="6.01" y2="6"/>
                <line x1="6" y1="18" x2="6.01" y2="18"/>
            </svg>
        );
    }
    if (lower.includes("frontend") || lower.includes("web") || lower.includes("ui")) {
        return (
            <svg style={{ width: "1.375rem", height: "1.375rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
                <rect x="2" y="3" width="20" height="14" rx="2" ry="2"/>
                <line x1="8" y1="21" x2="16" y2="21"/>
                <line x1="12" y1="17" x2="12" y2="21"/>
            </svg>
        );
    }
    return (
        <svg style={{ width: "1.375rem", height: "1.375rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round">
            <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/>
        </svg>
    );
}

function TerminalIcon() {
    return (
        <svg style={{ width: "0.875rem", height: "0.875rem" }} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
            <polyline points="4 17 10 11 4 5"/>
            <line x1="12" y1="19" x2="20" y2="19"/>
        </svg>
    );
}

// "branch <name>" or "worktree <short session id>".
function sourceLabel(source: string): string {
    const [kind, ...rest] = source.split(":");
    const ref = rest.join(":");
    return `${kind} ${kind === "worktree" ? ref.slice(0, 8) : ref}`.trim();
}

// What the service was last deployed well from: "branch:<name>" or "worktree:<session id>"
// (an agent's unreviewed work, highlighted so nobody mistakes it for the branch).
function ServiceSource({ source }: { source: string }) {
    if (!source) return null;
    if (source.startsWith("worktree:")) {
        return (
            <div className="deploy_section__card_env deploy_section__card_source--worktree" title={`Deployed from agent session ${source.slice("worktree:".length)} (not reviewed)`}>
                {sourceLabel(source)} · unreviewed
            </div>
        );
    }
    return <div className="deploy_section__card_env">{sourceLabel(source)}</div>;
}

// Observer: the context toggle reads appStore.state.contextRefs.
const ServiceCard = observer(({ svc, store }: { svc: DeploymentService; store: DeploymentSectionStore }) => {
    const ref = { type: "service" as const, id: svc.name, env: store.activeEnv, label: `${svc.name} (${store.activeEnv})` };
    const isInContext = appStore.state.isContextRef(ref);
    return (
    <div className="deploy_section__card">
        <div className="deploy_section__card_header">
            <div className="deploy_section__card_icon_placeholder">
                <ServiceIcon name={svc.name} />
            </div>
            <div className="deploy_section__card_meta">
                <div className="deploy_section__card_name">{svc.name}</div>
                <ServiceSource source={svc.source} />
                {svc.unfinished_source && (
                    <div
                        className="deploy_section__card_env"
                        title="The agent restarted during this deploy, so its end was not seen. It is not known which build runs."
                    >
                        {svc.failed_source ? "earlier" : "last"} deploy: {sourceLabel(svc.unfinished_source)}, result unknown
                    </div>
                )}
                {svc.failed_source && (
                    <div
                        className="deploy_section__card_env deploy_section__card_source--failed"
                        title="The last deploy did not end well. It may have replaced the service before it failed, so the running build is not certain."
                    >
                        last deploy failed: {sourceLabel(svc.failed_source)}
                    </div>
                )}
            </div>
            {svc.status && (
                <span className={`deploy_section__card_status_badge deploy_section__card_status--${svc.status}`}>
                    {svc.status}
                </span>
            )}
        </div>
        <div className="deploy_section__card_footer">
            <button
                className="deploy_section__card_btn"
                onClick={() => store.showServiceLogs(svc)}
            >
                Logs
            </button>
            <button
                className="deploy_section__card_btn deploy_section__card_btn--deploy"
                onClick={() => store.deployService(svc)}
                disabled={store.isBootstrapping}
                title={store.isBootstrapping ? t("deploy_bootstrap_running") : undefined}
            >
                Deploy
            </button>
            <button
                className="deploy_section__card_btn deploy_section__card_btn--terminal"
                onClick={() => store.openServiceTerminal(svc)}
                title={`Open terminal for ${svc.name}`}
            >
                <TerminalIcon />
            </button>
            <button
                className={"deploy_section__card_btn deploy_section__card_btn--context" + (isInContext ? " deploy_section__card_btn--context_active" : "")}
                onClick={() => appStore.state.toggleContextRef(ref)}
                title={isInContext ? "Remove from agent context" : "Add to agent context"}
            >@</button>
        </div>
    </div>
    );
});

const NewTerminalModal = ({ store, onClose }: { store: DeploymentSectionStore; onClose: () => void }) => {
    const [selectedEnv, setSelectedEnv] = useState(store.activeEnv || store.envs[0] || "");
    const [selectedService, setSelectedService] = useState<string | null>(null);
    const [selectedAgent, setSelectedAgent] = useState<string | null>(null);
    const [error, setError] = useState<string | null>(null);

    const services = store.envList.find(e => e.name === selectedEnv)?.services ?? [];
    const agentSessions = store.agentSessions;

    useEffect(() => { store.setTerminalModalEnv(selectedEnv || null); }, [selectedEnv]);
    useEffect(() => () => store.setTerminalModalEnv(null), []);

    const handleOpen = async () => {
        setError(null);
        try {
            if (selectedAgent) await store.openNewInlineTerminal(null, null, selectedAgent);
            else await store.openNewInlineTerminal(selectedService, selectedEnv || null);
            onClose();
        } catch (e) {
            setError(e instanceof Error ? e.message : String(e));
        }
    };

    return (
        <div className="deploy_section__new_terminal_modal_backdrop" onClick={onClose}>
            <div className="deploy_section__new_terminal_modal" onClick={e => e.stopPropagation()}>
                <div className="deploy_section__new_terminal_modal_title">New Terminal</div>
                {store.envs.length > 1 && (
                    <div className="deploy_section__new_terminal_modal_section">
                        <div className="deploy_section__new_terminal_modal_label">Environment</div>
                        <div className="deploy_section__env_tabs">
                            {store.envs.map(env => (
                                <button
                                    key={env}
                                    className={"deploy_section__env_tab" + (env === selectedEnv ? " active" : "")}
                                    onClick={() => setSelectedEnv(env)}
                                >
                                    {env}
                                </button>
                            ))}
                        </div>
                    </div>
                )}
                <div className="deploy_section__new_terminal_modal_section">
                    <div className="deploy_section__new_terminal_modal_label">Service</div>
                    <div className="deploy_section__new_terminal_modal_services">
                        <button
                            className={"deploy_section__new_terminal_modal_service" + (selectedService === null && !selectedAgent ? " active" : "")}
                            onClick={() => { setSelectedService(null); setSelectedAgent(null); }}
                        >
                            Generic Shell
                        </button>
                        {services.map(svc => (
                            <button
                                key={svc.name}
                                className={"deploy_section__new_terminal_modal_service" + (selectedService === svc.name && !selectedAgent ? " active" : "")}
                                onClick={() => { setSelectedService(svc.name); setSelectedAgent(null); }}
                            >
                                {svc.name}
                            </button>
                        ))}
                    </div>
                </div>
                {agentSessions.length > 0 && (
                    <div className="deploy_section__new_terminal_modal_section">
                        <div className="deploy_section__new_terminal_modal_label">Agent session jail</div>
                        <div className="deploy_section__new_terminal_modal_services">
                            {agentSessions.map(s => (
                                <button
                                    key={s.id}
                                    title="Shell inside this agent's jail: its processes, files and localhost"
                                    className={"deploy_section__new_terminal_modal_service" + (selectedAgent === s.id ? " active" : "")}
                                    onClick={() => setSelectedAgent(s.id)}
                                >
                                    {agentSessionLabel(s)}
                                </button>
                            ))}
                        </div>
                    </div>
                )}
                {error && <div className="deploy_section__new_terminal_modal_error">{error}</div>}
                <div className="deploy_section__new_terminal_modal_actions">
                    <button className="deploy_section__new_terminal_modal_cancel" onClick={onClose}>Cancel</button>
                    <button className="deploy_section__deploy_btn" onClick={handleOpen}>Open</button>
                </div>
            </div>
        </div>
    );
};

// Owns the sizes while dragging; the panes are props, so a tick re-renders only this component.
const ServicesLogsSplit = ({ sizesRef, servicesPane, logsPane }: {
    sizesRef: React.MutableRefObject<number[]>;
    servicesPane: React.ReactNode;
    logsPane: React.ReactNode;
}) => {
    const [sizes, setSizes] = useState<number[]>(sizesRef.current);
    return (
        <Split
            split="horizontal"
            sizes={sizes}
            onChange={(s: number[]) => { sizesRef.current = s; setSizes(s); }}
        >
            <SplitPane minSize={60}>{servicesPane}</SplitPane>
            <SplitPane minSize={60}>{logsPane}</SplitPane>
        </Split>
    );
};

export const DeploymentSection = container((props: {
    store: DeploymentSectionStore;
}) => {
    const store = props.store;
    const logContentRef = useRef<HTMLDivElement>(null);
    const pinchInitialFontSizeRef = useRef(store.logFontSize);
    // Last sizes of the services/logs split; the split keeps its own state so a drag does not re-render this section.
    const splitSizesRef = useRef<number[]>([Infinity, 200]);
    const [mobileAccordionIndex, setMobileAccordionIndex] = useState(0);
    const [errorExpanded, setErrorExpanded] = useState(false);
    const [showNewTerminalModal, setShowNewTerminalModal] = useState(false);
    const [closeConfirmSessionId, setCloseConfirmSessionId] = useState<string | null>(null);
    const [closeConfirmLogTabId, setCloseConfirmLogTabId] = useState<string | null>(null);
    const [showDeployEnvModal, setShowDeployEnvModal] = useState(false);
    const [stopBootstrapName, setStopBootstrapName] = useState<string | null>(null);
    const [deployEnvModalActiveId, setDeployEnvModalActiveId] = useState<string | null>(null);
    const newTerminalBtnRef = useRef<HTMLButtonElement>(null);
    const listRef = useRef<VListHandle>(null);
    // Whether we auto-follow new output. The backend caps output_lines at 1000 then just
    // rotates, so once saturated the count is constant: we re-pin manually on every change.
    // Detach only on genuine user scroll-up intent (wheel/touch); reattach when a scroll
    // event lands at the bottom. Scroll events that did not move scrollTop (content growth)
    // are ignored, and so is a hidden pane (the browser resets scrollTop to 0 there).
    const followRef = useRef(true);
    const lastTouchYRef = useRef(0);
    const lastLogOffsetRef = useRef(-1);

    const project = appStore.agent.session.project;

    const activeTab = store.activeSubTab;
    const setActiveTab = (tab: SubTab) => store.setActiveSubTab(tab);

    useEffect(() => {
        if (store.logTabs.length > 0) {
            setActiveTab("services");
            if (store.isMobile) setMobileAccordionIndex(1);
        }
    }, [store.logActionCount]);

    useEffect(() => {
        if (store.logTabs.length === 0) setMobileAccordionIndex(0);
    }, [store.logTabs.length]);


    useInputEvent('pinch', (e) => {
        if (e.phase === 'start') {
            pinchInitialFontSizeRef.current = store.logFontSize;
        } else if (e.phase === 'change') {
            const next = Math.min(32, Math.max(8, Math.round(pinchInitialFontSizeRef.current * e.scale)));
            if (next !== store.logFontSize) store.setLogFontSize(next);
        }
    }, [store], { target: logContentRef });

    const displayedServices = store.filteredServices;

    const envOptions = store.envList.map(e => ({
        value: e.name,
        title: e.name,
        content: (
            <span className="deploy_section__env_option">
                {e.short_error && <Icon name="warning" className="deploy_section__env_option_error" />}
                <span className="deploy_section__env_option_name">{e.name}</span>
                {e.is_refreshing && <span className="deploy_section__env_spinner" title="Refreshing services…" />}
            </span>
        ),
    }));

    const gridContent = store.activeEnvError ? (
        <div
            className={"deploy_section__error_banner" + (store.activeEnvErrorDetail ? " deploy_section__error_banner--clickable" : "")}
            onClick={() => store.activeEnvErrorDetail && setErrorExpanded(v => !v)}
        >
            <span className="deploy_section__error_banner_icon"><Icon name="warning" /></span>
            <div className="deploy_section__error_banner_body">
                <div className="deploy_section__error_banner_summary">
                    {store.activeEnvError}
                    {store.activeEnvErrorDetail && (
                        <span className="deploy_section__error_banner_toggle">
                            {errorExpanded ? " ▲ hide detail" : " ▼ show detail"}
                        </span>
                    )}
                </div>
                {errorExpanded && store.activeEnvErrorDetail && (
                    <pre className="deploy_section__error_banner_detail">{store.activeEnvErrorDetail}</pre>
                )}
            </div>
        </div>
    ) : displayedServices.length === 0 ? (
        <div className="deploy_section__empty">
            {store.services.length > 0 ? "No services match your search."
                // Before the first check nothing is known: the notice above says so.
                : store.activeEnvData && !store.activeEnvData.services_at ? null
                : "No services discovered yet."}
        </div>
    ) : (
        <div className={"deploy_section__grid" + (store.isServicesStale ? " deploy_section__grid--stale" : "")}>
            {(() => {
                const items: React.ReactNode[] = [];
                let lastLetter = '';
                for (const svc of displayedServices) {
                    const letter = svc.name[0]?.toUpperCase() ?? '#';
                    if (letter !== lastLetter) {
                        items.push(<div key={`lh-${letter}`} className="deploy_section__letter_header">{letter}</div>);
                        lastLetter = letter;
                    }
                    items.push(<ServiceCard key={svc.name} svc={svc} store={store} />);
                }
                return items;
            })()}
        </div>
    );

    // Laid over the top padding of the list, so the list does not move when it comes and goes.
    const servicesNotice = store.servicesNotice && (
        <div className="deploy_section__notice">
            {store.servicesNotice.busy && <span className="deploy_section__env_spinner" />}
            {store.servicesNotice.text}
        </div>
    );

    const serviceGrid = (
        <div className="deploy_section__services_scroll">
            {servicesNotice}
            {gridContent}
        </div>
    );

    const logTabBar = (
        <TabList className={`deploy_section__log_pane_tabs ${SWIPE_GUARD_CLASS}`} activeKey={store.activeLogTabId} fades
            onReorder={(_, from, to) => store.reorderLogTabs(from, to)}>
            {store.logTabs.map(tab => (
                <div
                    key={tab.id}
                    className={"deploy_section__log_pane_tab" + (store.activeLogTabId === tab.id ? " active" : "")}
                    {...{ [TAB_ACTIVE_ATTR]: store.activeLogTabId === tab.id ? "" : undefined }}
                    {...{ [TAB_REORDER_ATTR]: "log" }}
                    onClick={() => store.selectLogTab(tab.id)}
                >
                    <span className="deploy_section__log_pane_tab_label">{tab.label}</span>
                    <span
                        className="deploy_section__log_pane_tab_close"
                        onClick={e => {
                            e.stopPropagation();
                            const running = store.processes.some(p => p.name === tab.label && !p.is_finished);
                            // Closing a running bootstrap loses nothing, so there is nothing to ask.
                            if (running && tab.label.startsWith("Bootstrap: ")) store.closeLogTab(tab.id);
                            else setCloseConfirmLogTabId(tab.id);
                        }}
                    >
                        ×
                    </span>
                </div>
            ))}
        </TabList>
    );

    const bootstrapResult = store.bootstrapResult;
    // The end of a bootstrap is said in a last row of its log.
    const logData = bootstrapResult !== null
        ? [...store.deployLogs, t(bootstrapResult ? "deploy_bootstrap_done"
            : store.bootstrapStopped ? "deploy_bootstrap_stopped" : "deploy_bootstrap_failed")]
        : store.isDeploying ? [...store.deployLogs, CURSOR_ROW] : store.deployLogs;

    // Re-pin to the latest line whenever content changes while the user is at the
    // bottom. deployLogBaseIndex is in the deps because during rotation the count
    // stays flat and only the base index moves -- the signal native follow misses.
    useEffect(() => {
        if (followRef.current) {
            listRef.current?.scrollToIndex(logData.length - 1, { align: "end" });
        }
    }, [logData.length, store.deployLogBaseIndex]);

    // Mount scrolled to the latest line (restored scrollback starts at the bottom, like a terminal),
    // and again when the log tab changes or the list appears. virtua ignores scroll commands until it
    // has measured, hence the retry.
    const logDataLenRef = useRef(0);
    logDataLenRef.current = logData.length;
    const logEmpty = logData.length === 0;
    useEffect(() => {
        if (logEmpty) return;
        followRef.current = true;
        lastLogOffsetRef.current = -1;
        let tries = 0;
        let raf = 0;
        const go = () => {
            const h = listRef.current;
            if (!h) return;
            h.scrollToIndex(Math.max(0, logData.length - 1), { align: "end" });
            if (++tries < 5 && h.scrollOffset + h.viewportSize < h.scrollSize - LOG_BOTTOM_EPS_PX) raf = requestAnimationFrame(go);
        };
        go();
        // Rows re-measured (word wrap, font size, late layout) change the content height: keep following.
        const inner = logContentRef.current?.querySelector(".deploy_section__log_pane_content > div");
        const ro = new ResizeObserver(() => {
            if (followRef.current) listRef.current?.scrollToIndex(Math.max(0, logDataLenRef.current - 1), { align: "end" });
        });
        if (inner) ro.observe(inner);
        return () => { cancelAnimationFrame(raf); ro.disconnect(); };
    }, [logEmpty, store.activeLogTabId]);

    const logOutput = (
        <div className="deploy_section__log_pane_body">
            {store.runningBootstrap && (
                <button
                    className="deploy_section__log_stop_btn"
                    onClick={() => setStopBootstrapName(store.runningBootstrap!.name)}
                >
                    {t("deploy_bootstrap_stop")}
                </button>
            )}
            <div className="deploy_section__log_modifiers">
                <button
                    className={"deploy_section__log_modifier_btn" + (store.wordWrap ? " deploy_section__log_modifier_btn--active" : "")}
                    title={store.wordWrap ? "Disable word wrap" : "Enable word wrap"}
                    onClick={() => store.setWordWrap(!store.wordWrap)}
                >↵</button>
            </div>
            <div
                className="deploy_section__log_pane_viewport rr-block"
                ref={logContentRef}
                // Detach auto-follow only on real user scroll-up intent. wheel: deltaY<0.
                // touch: finger moving down (clientY increasing) drags content down = scroll up.
                onWheel={e => { if (e.deltaY < 0) followRef.current = false; }}
                onTouchStart={e => { lastTouchYRef.current = e.touches[0].clientY; }}
                onTouchMove={e => {
                    const y = e.touches[0].clientY;
                    if (y > lastTouchYRef.current) followRef.current = false;
                    lastTouchYRef.current = y;
                }}
            >
                {logEmpty ? (
                    <div className="deploy_section__log_pane_empty">No output yet.</div>
                ) : (
                    <VList
                        ref={listRef}
                        className={"deploy_section__log_pane_content" + (store.wordWrap ? " deploy_section__log_pane_content--wrap" : "")}
                        style={{ fontSize: store.logFontSize }}
                        data={logData}
                        bufferSize={LOG_OVERSCAN_PX}
                        onScroll={() => {
                            const h = listRef.current;
                            if (!h || !logContentRef.current?.clientWidth) return;
                            if (h.scrollOffset === lastLogOffsetRef.current) return;
                            lastLogOffsetRef.current = h.scrollOffset;
                            // Reattach only on the trustworthy direction: genuinely reaching the bottom.
                            if (h.scrollOffset + h.viewportSize >= h.scrollSize - LOG_BOTTOM_EPS_PX) followRef.current = true;
                        }}
                    >
                        {(line, i) => {
                            // Absolute line index as key: stable across scrollback eviction.
                            const style = { paddingTop: i === 0 ? LOG_SPACER_PX : 0, paddingBottom: i === logData.length - 1 ? LOG_SPACER_PX : 0 };
                            return (
                                <div key={store.deployLogBaseIndex + i} style={style}>
                                    {line === CURSOR_ROW
                                        ? <div className="deploy_section__log_line deploy_section__log_line--cursor">▋</div>
                                        : <div className="deploy_section__log_line" dangerouslySetInnerHTML={{ __html: ansiToHtml(line as string) }} />}
                                </div>
                            );
                        }}
                    </VList>
                )}
            </div>
        </div>
    );

    const logPane = (
        <div className="deploy_section__log_pane">
            {logTabBar}
            {logOutput}
        </div>
    );

    const mobileLogPane = (
        <div className="deploy_section__log_pane deploy_section__log_pane--accordion">
            {logTabBar}
            {logOutput}
        </div>
    );

    // Beside the environment select, which says what it bootstraps.
    const bootstrapButton = store.activeEnvData?.supports_bootstrap && (
        <button
            className="deploy_section__bootstrap_btn"
            onClick={() => store.isBootstrapping
                ? store.showBootstrapLog(store.activeEnvData!.name)
                : store.askBootstrap()}
        >
            {store.isBootstrapping && <span className="deploy_section__env_spinner" />}
            {t(store.isBootstrapping ? "deploy_bootstrapping" : "deploy_bootstrap")}
        </button>
    );

    let servicesBody: React.ReactNode;
    if (store.isMobile) {
        const accordionItems: AccordionItem[] = [
            {
                header: "Services",
                content: (
                    <>
                        <div className="deploy_section__toolbar deploy_section__toolbar--accordion">
                            <SelectInput
                                className="deploy_section__env_select"
                                value={store.activeEnv}
                                options={envOptions}
                                placeholder={envOptions.length ? undefined : "No environments – configure"}
                                isDisabled={!envOptions.length}
                                onChange={v => v && store.setActiveEnv(v)}
                            />
                            {bootstrapButton}
                            <TextInput
                                className="deploy_section__search_input"
                                placeholder="Search services…"
                                value={store.searchQuery}
                                onChange={v => store.setSearchQuery(v)}
                            />
                        </div>
                        <div className="deploy_section__accordion_section">
                            {servicesNotice}
                            {gridContent}
                        </div>
                    </>
                ),
            },
        ];
        if (store.logTabs.length > 0) {
            accordionItems.push({
                header: "Logs",
                content: mobileLogPane,
            });
        }
        servicesBody = (
            <div className="deploy_section__services_scroll deploy_section__services_scroll--accordion">
                <Accordion
                                    items={accordionItems}
                                    openIndex={mobileAccordionIndex}
                                    onOpenChange={setMobileAccordionIndex}
                                    collapsedAtBottom={appStore.settings.accordionCollapsedBottom}
                                />
            </div>
        );
    } else if (!store.isMobile && store.logTabs.length > 0) {
        servicesBody = (
            <ServicesLogsSplit sizesRef={splitSizesRef} servicesPane={serviceGrid} logsPane={logPane} />
        );
    } else {
        servicesBody = serviceGrid;
    }

    const allBrowserTabs = store.allBrowserTabs;
    const effectiveActiveBrowserId = store.activeBrowserTabId &&
        allBrowserTabs.some(t => t.id === store.activeBrowserTabId)
        ? store.activeBrowserTabId
        : allBrowserTabs[allBrowserTabs.length - 1]?.id ?? null;

    const desktopBrowserContent = (
        <div className="deploy_section__browser_panel">
            <TabList className={`deploy_section__browser_tabs_bar ${SWIPE_GUARD_CLASS}`} activeKey={effectiveActiveBrowserId} fades>
                {allBrowserTabs.map(tab => (
                    <div
                        key={tab.id}
                        className={"deploy_section__browser_tab" + (tab.id === effectiveActiveBrowserId ? " active" : "")}
                        {...{ [TAB_ACTIVE_ATTR]: tab.id === effectiveActiveBrowserId ? "" : undefined }}
                        onClick={() => store.setActiveBrowserTab(tab.id)}
                    >
                        <span className="deploy_section__browser_tab_label">
                            {tab.session?.name || shownAddress(tab.session?.current_url) || "New Tab"}
                        </span>
                        <span
                            className="deploy_section__browser_tab_close"
                            onClick={e => { e.stopPropagation(); void store.removeBrowserSession(tab.id); }}
                        >×</span>
                    </div>
                ))}
                <button
                    className="deploy_section__browser_new_tab_btn"
                    {...{ [TAB_STICKY_END_ATTR]: "" }}
                    onClick={() => store.openInlineBrowserTab()}
                    title="New tab"
                >+</button>
            </TabList>
            <div className="deploy_section__browser_content">
                {allBrowserTabs.length === 0 ? (
                    <div className="deploy_section__browser_empty">
                        <button
                            className="deploy_section__deploy_btn"
                            onClick={() => store.openInlineBrowserTab()}
                        >New Tab</button>
                    </div>
                ) : (
                    allBrowserTabs.map(tab => (
                        <BrowserStreamModal
                            key={tab.id}
                            isOpen={tab.id === effectiveActiveBrowserId}
                            browserSessionId={tab.id}
                            session={tab.session}
                            whepUrl={tab.session?.whep_url ?? null}
                            url={shownAddress(tab.session?.current_url)}
                            onClose={() => void store.removeBrowserSession(tab.id)}
                        />
                    ))
                )}
            </div>
        </div>
    );

    const effectiveActiveTerminalId = store.activeTerminalTabId &&
        store.terminalSessions.some(s => s.id === store.activeTerminalTabId)
        ? store.activeTerminalTabId
        : store.terminalTabs[0]?.id ?? null;

    const desktopTerminalContent = (
        <div className="deploy_section__terminal_panel">
            <TabList className={`deploy_section__terminal_tabs_bar ${SWIPE_GUARD_CLASS}`} activeKey={effectiveActiveTerminalId} fades
                onReorder={store.canOrderTerminals ? (_, from, to) => store.reorderTerminalTabs(from, to) : undefined}>
                {store.terminalTabs.map(session => (
                    <div
                        key={session.id}
                        className={"deploy_section__terminal_tab" + (session.id === effectiveActiveTerminalId ? " active" : "") + (session.is_alive ? "" : " ended")}
                        title={session.is_alive ? undefined : t("deploy_terminal_ended")}
                        {...{ [TAB_ACTIVE_ATTR]: session.id === effectiveActiveTerminalId ? "" : undefined }}
                        {...{ [TAB_REORDER_ATTR]: store.canOrderTerminals ? "terminal" : undefined }}
                        onClick={() => store.setActiveTerminalTab(session.id)}
                    >
                        <span className="deploy_section__terminal_tab_label">{session.name || session.id}</span>
                        {session.owner && <span className="deploy_section__terminal_tab_owner">{session.owner}</span>}
                        <span
                            className="deploy_section__terminal_tab_close"
                            onClick={e => { e.stopPropagation(); setCloseConfirmSessionId(session.id); }}
                        >×</span>
                    </div>
                ))}
                <div className="deploy_section__terminal_new_tab_wrapper" {...{ [TAB_STICKY_END_ATTR]: "" }}>
                    <button
                        ref={newTerminalBtnRef}
                        className="deploy_section__terminal_new_tab_btn"
                        onClick={() => setShowNewTerminalModal(true)}
                        title="New terminal"
                    >+</button>
                </div>
            </TabList>
            <div className="deploy_section__terminal_content">
                {store.terminalSessions.length === 0 ? (
                    <div className="deploy_section__terminal_empty">
                        <button
                            className="deploy_section__deploy_btn"
                            onClick={() => setShowNewTerminalModal(true)}
                        >New Terminal</button>
                    </div>
                ) : (
                    store.terminalSessions.map(session => (
                        <TerminalModal
                            key={session.id}
                            sessionId={session.id}
                            isNew={store.newTerminalSessionIds.has(session.id)}
                            isOpen={session.id === effectiveActiveTerminalId}
                            label={session.name ?? ""}
                            onClose={() => setCloseConfirmSessionId(session.id)}
                        />
                    ))
                )}
            </div>
        </div>
    );

    return (
        <>
            <div className={"deploy_section" + (store.isMobile ? " deploy_section--mobile" : "")}>
                <div className="deploy_section__header">
                    <TabList className={`deploy_section__tabs ${SWIPE_GUARD_CLASS}`} activeKey={activeTab} fades>
                        {SUB_TABS.map(tab => (
                            <button
                                key={tab.key}
                                className={"deploy_section__tab" + (activeTab === tab.key ? " active" : "")}
                                {...{ [TAB_ACTIVE_ATTR]: activeTab === tab.key ? "" : undefined }}
                                onClick={() => setActiveTab(tab.key)}
                            >
                                {tab.label}
                            </button>
                        ))}
                    </TabList>
                    <div className="deploy_section__header_actions">
                    {activeTab === "services" && (
                        <button
                            className="deploy_section__refresh_btn"
                            title={t("deploy_refresh")}
                            aria-label={t("deploy_refresh")}
                            disabled={!store.activeEnvData || store.isRefreshingServices}
                            onClick={() => store.refreshServices()}
                        >
                            {store.isRefreshingServices ? (
                                <span className="deploy_section__refresh_spinner" />
                            ) : (
                                <svg className="deploy_section__refresh_icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
                                    <polyline points="23 4 23 10 17 10"/>
                                    <path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>
                                </svg>
                            )}
                        </button>
                    )}
                    <button
                        className="deploy_section__configure_btn"
                        title="Configure deployment environments"
                        onClick={() => {
                            const firstEnvId = Object.keys(project?.deployment?.envs ?? {})[0] ?? null;
                            setDeployEnvModalActiveId(firstEnvId);
                            setShowDeployEnvModal(true);
                        }}
                    >
                        Configure
                    </button>
                    </div>
                </div>

                {activeTab === "services" && (
                    <>
                        {!store.isMobile && (
                            <div className="deploy_section__toolbar">
                                <SelectInput
                                    className="deploy_section__env_select"
                                    value={store.activeEnv}
                                    options={envOptions}
                                    placeholder={envOptions.length ? undefined : "No environments – configure"}
                                    isDisabled={!envOptions.length}
                                    onChange={v => v && store.setActiveEnv(v)}
                                />
                                {bootstrapButton}
                                <TextInput
                                    className="deploy_section__search_input"
                                    placeholder="Search services…"
                                    value={store.searchQuery}
                                    onChange={v => store.setSearchQuery(v)}
                                />
                            </div>
                        )}
                        <div className="deploy_section__body">
                            {servicesBody}
                        </div>
                    </>
                )}

                {activeTab === "browser" && (
                    <div className="deploy_section__body">
                        {desktopBrowserContent}
                    </div>
                )}

                {activeTab === "android" && (
                    <div className="deploy_section__body">
                        <AndroidPanel store={store} />
                    </div>
                )}

                {activeTab === "terminal" && (
                    <div className="deploy_section__body">
                        {desktopTerminalContent}
                    </div>
                )}
            </div>
            {showNewTerminalModal && (
                <NewTerminalModal
                    store={store}
                    onClose={() => setShowNewTerminalModal(false)}
                />
            )}
            {closeConfirmSessionId !== null && (
                <ConfirmDialog focusStart="main"
                    title="Close terminal?"
                    message="The session and its history will be lost."
                    confirmLabel="Close"
                    danger
                    onConfirm={() => { store.closeTerminalSession(closeConfirmSessionId); setCloseConfirmSessionId(null); }}
                    onCancel={() => setCloseConfirmSessionId(null)}
                />
            )}
            {closeConfirmLogTabId !== null && (() => {
                const tab = store.logTabs.find(t => t.id === closeConfirmLogTabId);
                const process = tab
                    ? store.processes.find(p => p.name === tab.label)
                    : null;
                const running = process ? !process.is_finished : false;
                return (
                    <ConfirmDialog focusStart="main"
                        title="Close tab?"
                        message={running
                            ? "This process is still running. Closing the tab will stop it."
                            : "Closing the tab will discard its output."}
                        confirmLabel="Close"
                        danger
                        onConfirm={() => { store.closeLogTab(closeConfirmLogTabId); setCloseConfirmLogTabId(null); }}
                        onCancel={() => setCloseConfirmLogTabId(null)}
                    />
                );
            })()}
            <BootstrapDialogs store={store} />
            {stopBootstrapName !== null && store.processes.some(p => p.name === stopBootstrapName && !p.is_finished) && (
                <ConfirmDialog focusStart="main"
                    title={t("deploy_bootstrap_stop_title")}
                    message={t("deploy_bootstrap_stop_text")}
                    confirmLabel={t("deploy_bootstrap_stop")}
                    danger
                    onConfirm={() => {
                        store.stopProcess(stopBootstrapName);
                        setStopBootstrapName(null);
                    }}
                    onCancel={() => setStopBootstrapName(null)}
                />
            )}
            {showDeployEnvModal && project && (
                <ConfigureDeploymentEnvModal
                    project={project}
                    activeId={deployEnvModalActiveId}
                    onActiveIdChange={setDeployEnvModalActiveId}
                    onClose={() => setShowDeployEnvModal(false)}
                />
            )}
        </>
    );
}, DeploymentSectionStore);
