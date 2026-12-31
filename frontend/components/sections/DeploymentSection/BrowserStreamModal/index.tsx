import { Icon } from "@/components/toolkit/Icon";
import React, { useEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { container } from "@/utils/mobx";
import { appStore } from "@/app_store";
import { BrowserStreamModalStore, NETWORK_FILTERS, matchesNetworkFilter } from "./store";
import { shownAddress } from "../store";
import type { NetworkFilter } from "./store";
import { StreamViewer, StreamViewerApi } from "@/components/toolkit/StreamViewer";
import { SWIPE_GUARD_CLASS } from "@/utils/swipe";
import { TextInput } from "@/components/toolkit/TextInput";
import { SelectInput } from "@/components/toolkit/SelectInput";
import { t } from "@/i18n";
import { VirtualKeyboard } from "@/components/toolkit/VirtualKeyboard";
import { isTouchDevice } from "@/utils/device";
import { keyNameToKeysym } from "@/utils/keysym";
import { EditMenu } from "./c.EditMenu";
import "./s.proxy_modal.css";

const DESKTOP_PRESETS = [
    { label: "Full HD", desc: "1920×1080", width: 1920, height: 1080 },
    { label: "HD+",     desc: "1440×900",  width: 1440, height: 900  },
    { label: "HD",      desc: "1280×720",  width: 1280, height: 720  },
    { label: "WXGA",    desc: "1366×768",  width: 1366, height: 768  },
    { label: "XGA",     desc: "1024×768",  width: 1024, height: 768  },
];

const MOBILE_PRESETS = [
    { label: "iPhone 14", desc: "390×844",  width: 390, height: 844  },
    { label: "iPhone SE", desc: "375×667",  width: 375, height: 667  },
    { label: "iPhone XR", desc: "414×896",  width: 414, height: 896  },
    { label: "Android M", desc: "360×800",  width: 360, height: 800  },
    { label: "iPad",      desc: "768×1024", width: 768, height: 1024 },
];

const QUALITY_PRESETS = [
    { label: "Ultra Low", desc: "200k · 10fps",  bitrate: 200,  framerate: 10 },
    { label: "Low",       desc: "500k · 15fps",  bitrate: 500,  framerate: 15 },
    { label: "Medium",    desc: "1.5M · 24fps",  bitrate: 1500, framerate: 24 },
    { label: "High",      desc: "2M · 30fps",    bitrate: 2000, framerate: 30 },
    { label: "Ultra",     desc: "4M · 30fps",    bitrate: 4000, framerate: 30 },
];

const REFRESH_RATE_OPTIONS = [
    { title: "60 fps",  value: "60"  },
    { title: "120 fps", value: "120" },
];


// Inputs from the parent; container() copies them onto the store.
type BrowserStreamModalProps = Partial<Pick<BrowserStreamModalStore,
    "isOpen" | "browserSessionId" | "whepUrl" | "url" | "session" | "onClose">>;

export const BrowserStreamModal = container((props: BrowserStreamModalProps & {
    store: BrowserStreamModalStore;
}) => {
    const store = props.store;
    const controlsRef = useRef<HTMLDivElement>(null);
    const [urlInput, setUrlInput] = useState(store.url);
    const [displayConfigOpen, setDisplayConfigOpen] = useState(false);

    // Long touch on the stream (phone): Copy / Paste / Select all at the touch point.
    const [menuPoint, setMenuPoint] = useState<{ x: number; y: number } | null>(null);
    const closeMenu = React.useCallback(() => setMenuPoint(null), []);
    const onLongPress = (x: number, y: number) => {
        if (window.matchMedia("(pointer: coarse)").matches) setMenuPoint({ x, y });
    };
    useEffect(() => { if (!store.isOpen) setMenuPoint(null); }, [store.isOpen]);

    const urlInputFocusedRef = useRef(false);

    useEffect(() => { setUrlInput(store.url); }, [store.browserSessionId]);
    useEffect(() => {
        const url = store.session?.current_url;
        if (url && !urlInputFocusedRef.current) setUrlInput(shownAddress(url));
    }, [store.session?.current_url]);

    // Close display config panel on click outside
    useEffect(() => {
        if (!displayConfigOpen) return;
        const handler = (e: MouseEvent) => {
            const target = e.target as HTMLElement;
            // The select popup is portaled to body; picking from it is not a click outside.
            if (target.closest?.(".select_input__popup, .select_input__backdrop")) return;
            if (controlsRef.current && !controlsRef.current.contains(target)) {
                setDisplayConfigOpen(false);
            }
        };
        // pointerdown: a touch on the stream makes no mouse events.
        document.addEventListener("pointerdown", handler);
        return () => document.removeEventListener("pointerdown", handler);
    }, [displayConfigOpen]);

    const sendKey = (keysym: number, pressed: boolean) => { void store.session?.key(keysym, pressed); };

    // On-screen keyboard (touch devices only): follows the focus of a text field on the remote page, opens on a
    // tap on one, and has its own button; keys go over the normal key path.
    const isTouch = isTouchDevice();
    const [vkbVisible, setVkbVisible] = useState(false);
    const vkbSpacerRef = useRef<HTMLDivElement>(null);
    const [vkbHeight, setVkbHeight] = useState(0);
    // The keyboard overlays the bottom of the screen; its spacer sits right above it in the layout.
    const menuBottomLimit = () => (vkbSpacerRef.current && vkbHeight > 0 ? vkbSpacerRef.current.getBoundingClientRect().top : 0);
    const handleVkbKey = (key: string) => {
        const keysym = keyNameToKeysym(key);
        if (!keysym) return;
        void store.session?.key_tap(keysym);
    };
    const handleVkbHeight = (height: number) => {
        if (vkbSpacerRef.current) vkbSpacerRef.current.style.height = `${height}px`;
        setVkbHeight(height);
    };
    // Number of the latest reason to drop a hit test answer that is still on its way.
    const tapRef = useRef(0);
    const setVkbByHand = (next: React.SetStateAction<boolean>) => { tapRef.current++; setVkbVisible(next); };
    useEffect(() => { tapRef.current++; }, [store.isOpen, store.browserSessionId]);
    useEffect(() => { if (!store.isOpen) setVkbVisible(false); }, [store.isOpen]);
    // The remote page reports whether an editable element is focused: show/hide with it.
    const focusEditable = store.session?.focus_editable ?? false;
    useEffect(() => { if (isTouch) setVkbVisible(focusEditable); }, [focusEditable, isTouch]);
    // A field that kept the focus reports nothing when tapped again, so the tap itself is asked about.
    const onShortTap = (x: number, y: number) => {
        if (!isTouch) return;
        const tap = ++tapRef.current;
        store.session?.hit_test(x, y).then(
            (hit) => { if (tap === tapRef.current && hit.is_text_field) setVkbVisible(true); },
            () => {},   // the keyboard stays as it is
        );
    };

    // DevTools resize drag
    const devtoolsResizeRef = useRef<{ startY: number; startH: number } | null>(null);
    const [devtoolsResizeDragging, setDevtoolsResizeDragging] = useState(false);

    const onDevtoolsResizeStart = (e: React.MouseEvent) => {
        e.preventDefault();
        devtoolsResizeRef.current = { startY: e.clientY, startH: store.devtoolsHeight };
        setDevtoolsResizeDragging(true);
        const onMove = (ev: MouseEvent) => {
            if (!devtoolsResizeRef.current) return;
            const dy = devtoolsResizeRef.current.startY - ev.clientY;
            store.setDevtoolsHeight(devtoolsResizeRef.current.startH + dy);
        };
        const onUp = () => {
            devtoolsResizeRef.current = null;
            setDevtoolsResizeDragging(false);
            window.removeEventListener("mousemove", onMove);
            window.removeEventListener("mouseup", onUp);
        };
        window.addEventListener("mousemove", onMove);
        window.addEventListener("mouseup", onUp);
    };

    // Console expression input
    const [consoleInput, setConsoleInput] = useState("");

    const executeConsole = () => {
        const expr = consoleInput.trim();
        if (!expr) return;
        setConsoleInput("");
        store.executeJs(expr);
    };

    const devtoolsPanel = store.devtoolsOpen ? (
        <DevtoolsPanel store={store} onResizeStart={onDevtoolsResizeStart} resizeDragging={devtoolsResizeDragging} consoleInput={consoleInput} setConsoleInput={setConsoleInput} onConsoleSubmit={executeConsole} />
    ) : null;

    const selectPreset = (viewer: StreamViewerApi, width: number, height: number, mode: "desktop" | "mobile") => {
        store.setProxyViewMode(mode);
        viewer.resetZoom();
        setDisplayConfigOpen(false);
        viewer.showLoading();
        void store.session?.resize(width, height);
    };

    const selectQuality = (viewer: StreamViewerApi, bitrate: number, framerate: number) => {
        setDisplayConfigOpen(false);
        viewer.showLoading();
        void store.session?.set_quality(bitrate, framerate);
    };

    const selectRefreshRate = (viewer: StreamViewerApi, value: string | null) => {
        const rate = Number(value);
        if (!value || rate === store.session?.refresh_rate) return;
        // The browser restarts and reloads its page, like a resize.
        setDisplayConfigOpen(false);
        viewer.showLoading();
        void store.session?.set_refresh_rate(rate);
    };

    const isInContext = appStore.state.isContextRef({ type: "browser", id: store.browserSessionId });
    const toggleBrowserContext = () => {
        appStore.state.toggleContextRef({
            type: "browser",
            id: store.browserSessionId,
            label: store.url || store.browserSessionId,
        });
    };

    // Floating controls inside the stream (display presets, quality, agent context, pinch).
    const contentControls = (viewer: StreamViewerApi) => (
        <div ref={controlsRef} className="proxy_modal__content_controls">
            {displayConfigOpen && (
                <div className="proxy_modal__display_config">
                    <div className="proxy_modal__display_config_section">Desktop</div>
                    {DESKTOP_PRESETS.map(p => (
                        <button
                            key={p.label}
                            className={"proxy_modal__display_config_item" + (store.session?.width === p.width && store.session?.height === p.height ? " active" : "")}
                            onClick={() => selectPreset(viewer, p.width, p.height, "desktop")}
                        >
                            <span className="proxy_modal__display_config_label">{p.label}</span>
                            <span className="proxy_modal__display_config_desc">{p.desc}</span>
                        </button>
                    ))}
                    <div className="proxy_modal__display_config_section">Mobile</div>
                    {MOBILE_PRESETS.map(p => (
                        <button
                            key={p.label}
                            className={"proxy_modal__display_config_item" + (store.session?.width === p.width && store.session?.height === p.height ? " active" : "")}
                            onClick={() => selectPreset(viewer, p.width, p.height, "mobile")}
                        >
                            <span className="proxy_modal__display_config_label">{p.label}</span>
                            <span className="proxy_modal__display_config_desc">{p.desc}</span>
                        </button>
                    ))}
                    <div className="proxy_modal__display_config_section">Quality</div>
                    {QUALITY_PRESETS.map(p => (
                        <button
                            key={p.label}
                            className={"proxy_modal__display_config_item" + (store.session?.bitrate === p.bitrate && store.session?.framerate === p.framerate ? " active" : "")}
                            onClick={() => selectQuality(viewer, p.bitrate, p.framerate)}
                        >
                            <span className="proxy_modal__display_config_label">{p.label}</span>
                            <span className="proxy_modal__display_config_desc">{p.desc}</span>
                        </button>
                    ))}
                    <div className="proxy_modal__display_config_section">{t("browser_refresh_rate")}</div>
                    <div className="proxy_modal__display_config_select">
                        <SelectInput
                            value={String(store.session?.refresh_rate ?? 60)}
                            options={REFRESH_RATE_OPTIONS}
                            onChange={v => selectRefreshRate(viewer, v)}
                            placement="top"
                        />
                    </div>
                </div>
            )}
            <button
                className={"proxy_modal__btn" + (isInContext ? " active" : "")}
                onClick={toggleBrowserContext}
                title={isInContext ? "Remove from agent context" : "Add to agent context"}
            >@</button>
            {store.proxyViewMode === "desktop" && (
                <button
                    className={"proxy_modal__btn" + (viewer.pinchEnabled ? " active" : "")}
                    onClick={viewer.togglePinch}
                    title={viewer.pinchEnabled ? "Disable pinch zoom" : "Enable pinch zoom"}
                ><Icon name="expand" /></button>
            )}
            <button
                className={"proxy_modal__btn" + (displayConfigOpen ? " active" : "")}
                onClick={() => setDisplayConfigOpen(v => !v)}
                title="Display settings"
            ><Icon name="monitor" /></button>
        </div>
    );


    return (
        <div
            className={"proxy_modal " + SWIPE_GUARD_CLASS + (store.isOpen ? " proxy_modal--open" : "") + (store.proxyViewMode === "mobile" ? " proxy_modal--mobile-view" : "")}
        >
            <div className="proxy_modal__toolbar">
                <button
                    className="proxy_modal__btn"
                    title="Back"
                    onClick={() => {
                        sendKey(0xFFE9, true);
                        sendKey(0xFF51, true);
                        sendKey(0xFF51, false);
                        sendKey(0xFFE9, false);
                    }}
                ><Icon name="arrow-left" /></button>
                <button
                    className="proxy_modal__btn"
                    title="Reload"
                    onClick={() => {
                        sendKey(0xFFC2, true);
                        sendKey(0xFFC2, false);
                    }}
                ><Icon name="refresh" /></button>
                <div className="proxy_modal__url_form">
                    <TextInput
                        className="proxy_modal__url_input"
                        value={urlInput}
                        onChange={v => setUrlInput(v)}
                        submitOnEnter
                        selectOnFocus
                        onFocus={() => { urlInputFocusedRef.current = true; }}
                        onBlur={() => { urlInputFocusedRef.current = false; }}
                        onEnter={v => {
                            const url = v.trim();
                            if (url) store.navigate(url);
                        }}
                    />
                </div>
                {isTouch && (
                    <button
                        className={"proxy_modal__btn" + (vkbVisible ? " active" : "")}
                        title="Keyboard"
                        data-testid="browser-vkb-toggle"
                        onClick={() => setVkbByHand(v => !v)}
                    ><Icon name="keyboard" /></button>
                )}
                <button
                    className={"proxy_modal__btn" + (store.devtoolsOpen ? " active" : "")}
                    title="DevTools"
                    onClick={() => store.toggleDevtools()}
                ><Icon name="terminal" /></button>
            </div>
            <div className="proxy_modal__content">
                <StreamViewer
                    active={store.isOpen}
                    streamKey={store.browserSessionId}
                    whepUrl={store.whepUrl}
                    session={store.session}
                    viewMode={store.proxyViewMode}
                    cursor={store.cssCurrentCursor}
                    controls={contentControls}
                    onLongPress={onLongPress}
                    onShortTap={onShortTap}
                />
                <EditMenu session={store.session} point={menuPoint} onClose={closeMenu} bottomLimit={menuBottomLimit} layoutKey={vkbHeight} />
                {devtoolsPanel}
                {isTouch && <div ref={vkbSpacerRef} />}
            </div>
            {isTouch && (
                <VirtualKeyboard
                    visible={vkbVisible}
                    disableAutoClose
                    onKey={handleVkbKey}
                    onHeightChange={handleVkbHeight}
                    onVisibilityChange={setVkbByHand}
                />
            )}
        </div>
    );
}, BrowserStreamModalStore);

const DevtoolsPanel = observer((props: {
    store: BrowserStreamModalStore;
    onResizeStart: (e: React.MouseEvent) => void;
    resizeDragging: boolean;
    consoleInput: string;
    setConsoleInput: (v: string) => void;
    onConsoleSubmit: () => void;
}) => {
    const { store, onResizeStart, resizeDragging, consoleInput, setConsoleInput, onConsoleSubmit } = props;
    const consoleEntries = store.consoleEntries;
    const allNetworkRequests = store.networkRequests;
    const networkRequests = allNetworkRequests.filter(r => matchesNetworkFilter(r.resourceType, store.networkFilter));
    const errorCount = store.errorCount;
    const consoleBodyRef = useRef<HTMLDivElement>(null);

    useEffect(() => {
        if (store.devtoolsTab === "console" && consoleBodyRef.current) {
            consoleBodyRef.current.scrollTop = consoleBodyRef.current.scrollHeight;
        }
    }, [consoleEntries.length, store.devtoolsTab]);

    const netBodyRef = useRef<HTMLDivElement>(null);
    useEffect(() => {
        if (store.devtoolsTab === "network" && netBodyRef.current) {
            netBodyRef.current.scrollTop = netBodyRef.current.scrollHeight;
        }
    }, [networkRequests.length, store.devtoolsTab]);

    return (
        <div
            className="proxy_modal__devtools"
            style={{ height: store.devtoolsHeight }}
        >
            <div
                className={"proxy_modal__devtools_resize" + (resizeDragging ? " proxy_modal__devtools_resize--dragging" : "")}
                onMouseDown={onResizeStart}
            />
            {store.devtoolsOpening && (
                <div className="proxy_modal__preloader proxy_modal__preloader--overlay">
                    <div className="proxy_modal__spinner" />
                </div>
            )}
            <div className="proxy_modal__devtools_tabs">
                <button
                    className={"proxy_modal__devtools_tab" + (store.devtoolsTab === "network" ? " active" : "")}
                    onClick={() => store.setDevtoolsTab("network")}
                >
                    Network
                    {allNetworkRequests.length > 0 && (
                        <span className="proxy_modal__devtools_badge">{allNetworkRequests.length}</span>
                    )}
                </button>
                <button
                    className={"proxy_modal__devtools_tab" + (store.devtoolsTab === "console" ? " active" : "")}
                    onClick={() => store.setDevtoolsTab("console")}
                >
                    Console
                    {errorCount > 0 && (
                        <span className="proxy_modal__devtools_badge proxy_modal__devtools_badge--error">{errorCount}</span>
                    )}
                </button>
                <button
                    className="proxy_modal__devtools_clear"
                    onClick={() => {
                        if (store.devtoolsTab === "network") void store.session?.clear_network_log();
                        else void store.session?.clear_console();
                    }}
                >Clear</button>
            </div>

            {store.devtoolsTab === "network" && (
                <>
                    <div className="proxy_modal__devtools_filter">
                        {NETWORK_FILTERS.map(f => (
                            <button
                                key={f}
                                className={"proxy_modal__devtools_filter_btn" + (store.networkFilter === f ? " active" : "")}
                                onClick={() => store.setNetworkFilter(f as NetworkFilter)}
                            >{f}</button>
                        ))}
                    </div>
                    <div ref={netBodyRef} className="proxy_modal__devtools_body">
                        {networkRequests.length === 0
                            ? <div className="proxy_modal__devtools_empty">No requests</div>
                            : networkRequests.map(r => {
                                const statusCls = r.failed ? "--err" : r.status == null ? "--pending" : r.status < 400 ? "--ok" : "--err";
                                const durMs = r.duration != null ? (r.duration * 1000) : null;
                                const durLabel = durMs == null ? "…" : durMs < 1000 ? `${Math.round(durMs)}ms` : `${(durMs / 1000).toFixed(1)}s`;
                                const shortUrl = (() => { try { const u = new URL(r.url); return u.pathname + u.search; } catch { return r.url; } })();
                                return (
                                    <div key={r.requestId} className="proxy_modal__devtools_net_entry" title={r.url}>
                                        <span className="proxy_modal__devtools_net_method">{r.method}</span>
                                        <span className="proxy_modal__devtools_net_type">{r.resourceType}</span>
                                        <span className="proxy_modal__devtools_net_url">{shortUrl}</span>
                                        <span className={"proxy_modal__devtools_net_status proxy_modal__devtools_net_status" + statusCls}>
                                            {r.failed ? "ERR" : r.status ?? "…"}
                                        </span>
                                        <span className="proxy_modal__devtools_net_dur">{durLabel}</span>
                                    </div>
                                );
                            })
                        }
                    </div>
                </>
            )}

            {store.devtoolsTab === "console" && (
                <>
                    <div ref={consoleBodyRef} className="proxy_modal__devtools_body">
                        {consoleEntries.length === 0
                            ? <div className="proxy_modal__devtools_empty">No console output</div>
                            : consoleEntries.map((e, i) => {
                                const level = e.level === "exception" ? "error" : e.level;
                                const levelMod = level === "error" ? "--error" : level === "warn" ? "--warn" : level === "debug" ? "--debug" : "";
                                const levelIcon = <Icon name={level === "error" ? "x" : level === "warn" ? "warning" : level === "info" ? "info" : "chevron-right"} />;
                                return (
                                    <div key={i} className={"proxy_modal__devtools_entry" + (levelMod ? ` proxy_modal__devtools_entry${levelMod}` : "")}>
                                        <span className="proxy_modal__devtools_entry_level">{levelIcon}</span>
                                        <span className="proxy_modal__devtools_entry_text">{e.text}</span>
                                    </div>
                                );
                            })
                        }
                    </div>
                    <div className="proxy_modal__console_input_area">
                        <span style={{ color: "var(--color-text-muted)", fontFamily: "monospace", fontSize: "0.8125rem", userSelect: "none" }}>{">"}</span>
                        <TextInput
                            className="proxy_modal__console_input"
                            placeholder="Execute JavaScript…"
                            value={consoleInput}
                            onChange={setConsoleInput}
                            onEnter={() => onConsoleSubmit()}
                            submitOnEnter
                        />
                    </div>
                </>
            )}
        </div>
    );
});
