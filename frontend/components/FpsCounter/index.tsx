import React, { useEffect, useRef } from "react";
import "./s.fps_counter.css";

const LONG_FRAME_MS = 50;
const REFRESH_MS = 500;

// Debug overlay: current FPS, max FPS seen, count of long frames (> 50 ms).
// One rAF loop; the text is written straight to the DOM, no React state per frame.
export function FpsCounter() {
    const ref = useRef<HTMLDivElement>(null);

    useEffect(() => {
        let raf = 0;
        let last = performance.now();
        let windowStart = last;
        let frames = 0;
        let maxFps = 0;
        let longFrames = 0;

        const tick = (now: number) => {
            frames++;
            if (now - last > LONG_FRAME_MS) longFrames++;
            last = now;
            const elapsed = now - windowStart;
            if (elapsed >= REFRESH_MS) {
                const fps = Math.round((frames * 1000) / elapsed);
                if (fps > maxFps) maxFps = fps;
                if (ref.current) {
                    ref.current.textContent = `${fps} fps | max ${maxFps} | long ${longFrames}`;
                }
                frames = 0;
                windowStart = now;
            }
            raf = requestAnimationFrame(tick);
        };
        raf = requestAnimationFrame(tick);
        return () => cancelAnimationFrame(raf);
    }, []);

    return <div className="fps_counter" ref={ref}>-- fps</div>;
}
