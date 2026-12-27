import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { Clickable } from "@/components/toolkit/Clickable";
import { Icon } from "@/components/toolkit/Icon";
import { useWhepVideo } from "@/components/toolkit/StreamViewer/useWhepVideo";
import { appStore } from "@/app_store";
import type { BrowserSessionStore } from "@/app_store/agent/BrowserSession.generated";
import { t } from "@/i18n";
import { AgentToolsStore } from "./store";

// The agent stops the small video 10 s after the last call.
const SMALL_STREAM_KEEPALIVE_MS = 4_000;

function pictureOf(video: HTMLVideoElement): string | null {
    if (!video.videoWidth) return null;
    const canvas = document.createElement("canvas");
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const context = canvas.getContext("2d");
    if (!context) return null;
    context.drawImage(video, 0, 0);
    return canvas.toDataURL("image/jpeg", 0.8);
}

// The picture of a card: its live video, else the last picture, else the icon.
const CardScreen = observer(function CardScreen(props: { store: AgentToolsStore; browser: BrowserSessionStore }) {
    const { store, browser } = props;
    const screenRef = useRef<HTMLSpanElement>(null);
    const videoRef = useRef<HTMLVideoElement>(null);
    const [playing, setPlaying] = useState(false);
    const live = store.isLive(browser.id);
    const url = live ? browser.small_whep_url ?? null : null;

    useEffect(() => {
        const el = screenRef.current;
        if (!el) return;
        // Also reports a closed pane and a card scrolled out of the row.
        const io = new IntersectionObserver(
            (entries) => store.setSeen(browser.id, entries[entries.length - 1].intersectionRatio > 0),
            { threshold: [0, 0.01] },
        );
        io.observe(el);
        return () => { io.disconnect(); store.setSeen(browser.id, false); };
    }, [store, browser.id]);

    useEffect(() => {
        if (!live) return;
        const prolong = () => { browser.prolong_small_stream().catch(() => {}); };
        prolong();
        const timer = setInterval(prolong, SMALL_STREAM_KEEPALIVE_MS);
        return () => clearInterval(timer);
    }, [live, browser]);

    const keepPicture = () => {
        const picture = videoRef.current && pictureOf(videoRef.current);
        if (picture) store.pictures.set(browser.id, picture);
        setPlaying(false);
    };

    // A layout effect: its cleanup runs before the player's clears the video.
    useLayoutEffect(() => {
        if (!url) return;
        return keepPicture;
    }, [url]);

    useWhepVideo(videoRef, url, browser.id, keepPicture);

    const picture = store.overLimit(browser.id) ? undefined : store.pictures.get(browser.id);
    return (
        <span className="agent_tools__screen" ref={screenRef}>
            {!playing && (picture ? <img className="agent_tools__picture" src={picture} alt="" /> : <Icon name="browser" />)}
            <video ref={videoRef} className={`agent_tools__picture${playing ? "" : " agent_tools__picture--waiting"}`}
                   autoPlay muted playsInline onPlaying={() => setPlaying(true)} />
        </span>
    );
});

export const BrowserCard = observer(function BrowserCard(props: { store: AgentToolsStore; browser: BrowserSessionStore; folded: boolean }) {
    const { store, browser, folded } = props;
    const name = browser.name || browser.current_url || t("agent_tools_browser");
    return (
        <Clickable onClick={() => appStore.state.requestBrowser(browser.id)}>
            <button className={`agent_tools__card${folded ? " agent_tools__card--folded" : ""}`} title={name} data-testid="agent-tool-card">
                <span className="agent_tools__head">
                    <Icon name="browser" />
                    <span className="agent_tools__name">{name}</span>
                </span>
                {!folded && <CardScreen store={store} browser={browser} />}
            </button>
        </Clickable>
    );
});
