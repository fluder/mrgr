import React from "react";
import ReactDOM from "react-dom";
import "core-js/stable";
import "regenerator-runtime/runtime";

import { ErrorBoundary } from "@/components/toolkit/ErrorBoundary";
import { RecorderMark } from "@/components/RecorderMark";
import { startRecorder } from "@/recorder/recorder";
import { FpsCounter } from "@/components/FpsCounter";
import { App } from "@/components/App";
import { appStore } from "@/app_store";
import { InputProvider } from "@/components/toolkit/InputProvider";
import { UnsavedGuardDialog } from "@/components/toolkit/UnsavedGuard";
import { LoginExpiredDialog } from "@/components/LoginExpiredDialog";
import { EarlierWorkDialog } from "@/components/sections/DashboardSection/c.EarlierWorkDialog";
import { ReplayDebug } from "@/components/ReplayDebug";
import { defaultBindings } from "@/utils/input_manager/defaultBindings";

// PWA back-button guard.
// Android processes back presses at OS level before JS runs, so a single guard
// entry isn't enough — two rapid presses go base→exit before popstate fires.
// With GUARD_DEPTH entries above the base, N rapid presses land at depth-N,
// which still has canGoBack()=true so the PWA won't close.
// The handler replenishes all guards whenever the base is actually reached.
const PWA_GUARD_DEPTH = 3;
history.replaceState({ pwa_base: true }, "");
for (let i = 0; i < PWA_GUARD_DEPTH; i++) {
    history.pushState({ pwa_guard: true }, "");
}
window.addEventListener("popstate", (e) => {
    if ((e.state as any)?.pwa_base === true) {
        for (let i = 0; i < PWA_GUARD_DEPTH; i++) {
            history.pushState({ pwa_guard: true }, "");
        }
    }
});

void startRecorder();

function render() {
    const element = document.getElementById("application");
    if (element) {
        ReactDOM.render(
            <ErrorBoundary fallback={() => (
                <div style={{ padding: 24, font: "14px sans-serif" }}>
                    Something went wrong. <button onClick={() => window.location.reload()}>Reload</button>
                </div>
            )}>
                <InputProvider defaultBindings={defaultBindings}><App /><UnsavedGuardDialog /><LoginExpiredDialog /><EarlierWorkDialog /><RecorderMark /><ReplayDebug />{(window as any).config?.show_fps === true && <FpsCounter />}</InputProvider>
            </ErrorBoundary>,
            element,
        );
    }
}

// index.html starts main.js only after the Monaco loader has finished, which is usually
// after DOMContentLoaded.
if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", render);
} else {
    render();
}
