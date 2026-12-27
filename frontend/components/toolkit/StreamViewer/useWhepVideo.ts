import React, { useEffect, useRef } from "react";
import { appStore } from "@/app_store";

// Plays the WHEP stream at `whepUrl` (null = none) in the video, reconnecting while it lasts.
// `streamKey`: a change reconnects. `onDrop`: a connection dropped, its picture is about to be cleared.
export function useWhepVideo(videoRef: React.RefObject<HTMLVideoElement>, whepUrl: string | null, streamKey: string, onDrop?: () => void): void {
    const onDropRef = useRef(onDrop);
    onDropRef.current = onDrop;

    // WHEP video connection with retry backoff
    useEffect(() => {
        if (!whepUrl) return;
        const url = whepUrl;
        let cancelled = false;
        let activePc: RTCPeerConnection | null = null;

        const connect = async () => {
            let delay = 100;
            while (!cancelled) {
                const pc = new RTCPeerConnection();
                activePc = pc;
                pc.addTransceiver("video", { direction: "recvonly" });
                pc.ontrack = (e) => {
                    if (videoRef.current && e.streams[0]) videoRef.current.srcObject = e.streams[0];
                };
                try {
                    const offer = await pc.createOffer();
                    if (cancelled) { pc.close(); return; }
                    await pc.setLocalDescription(offer);
                    const res = await fetch(url, {
                        method: "POST",
                        headers: {
                            "Content-Type": "application/sdp",
                            // the stream server lets only the stream's own account read it
                            ...(appStore.account.token ? { Authorization: `Bearer ${appStore.account.token}` } : {}),
                        },
                        body: pc.localDescription!.sdp,
                    });
                    if (cancelled) { pc.close(); return; }
                    if (!res.ok) {
                        pc.close();
                        activePc = null;
                        await new Promise(r => setTimeout(r, delay));
                        delay = Math.min(delay * 2, 1000);
                        continue;
                    }
                    const sdp = await res.text();
                    if (cancelled) { pc.close(); return; }
                    await pc.setRemoteDescription({ type: "answer", sdp });
                    delay = 100;
                    // Wait until the connection drops before retrying
                    await new Promise<void>(resolve => {
                        const onState = () => {
                            const s = pc.connectionState;
                            if (s === "failed" || s === "closed" || s === "disconnected") resolve();
                        };
                        pc.addEventListener("connectionstatechange", onState);
                        onState();
                    });
                    pc.close();
                    activePc = null;
                    if (cancelled) return;
                    onDropRef.current?.();
                    if (videoRef.current) videoRef.current.srcObject = null;
                    await new Promise(r => setTimeout(r, delay));
                    delay = Math.min(delay * 2, 1000);
                } catch (err) {
                    pc.close();
                    activePc = null;
                    if (cancelled) return;
                    await new Promise(r => setTimeout(r, delay));
                    delay = Math.min(delay * 2, 1000);
                }
            }
        };

        connect();

        return () => {
            cancelled = true;
            if (activePc) activePc.close();
            activePc = null;
            if (videoRef.current) videoRef.current.srcObject = null;
        };
    }, [streamKey, whepUrl]);
}
