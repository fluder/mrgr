import React, { useEffect, useLayoutEffect, useRef, useState } from "react";
import { observer } from "mobx-react-lite";
import { Icon } from "@/components/toolkit/Icon";
import { useWhepVideo } from "@/components/toolkit/StreamViewer/useWhepVideo";
import { appStore } from "@/app_store";
import type { BrowserSessionStore } from "@/app_store/agent/BrowserSession.generated";
import { t } from "@/i18n";
import { AgentToolsStore } from "./store";
import { ToolCard, useSeen, type CardMotion } from "./c.ToolCard";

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
    const screenRef = useSeen(store, browser.id);
    const videoRef = useRef<HTMLVideoElement>(null);
    const [playing, setPlaying] = useState(false);
    const live = store.isLive(browser.id);
    const url = live ? browser.small_whep_url ?? null : null;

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

export const BrowserCard = observer(function BrowserCard(props: { store: AgentToolsStore; browser: BrowserSessionStore; folded: boolean; motion?: CardMotion }) {
    const { store, browser, folded } = props;
    const name = browser.name || browser.current_url || t("agent_tools_browser");
    return (
        <ToolCard store={store} id={browser.id} motion={props.motion} icon="browser" name={name} folded={folded} onClick={() => appStore.state.requestBrowser(browser.id)}>
            <CardScreen store={store} browser={browser} />
        </ToolCard>
    );
});
