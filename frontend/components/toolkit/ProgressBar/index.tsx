import React from "react";
import "./s.progress_bar.css";

// Horizontal bar. `fraction` 0..1 fills it; null = size unknown (indeterminate bar, static stripes).
export function ProgressBar(props: { fraction: number | null; className?: string }) {
    const { fraction } = props;
    const known = fraction !== null;
    const pct = known ? Math.round(Math.min(1, Math.max(0, fraction)) * 100) : 0;
    return (
        <div
            className={"progress_bar" + (known ? "" : " progress_bar--unknown") + (props.className ? " " + props.className : "")}
            role="progressbar"
            aria-valuemin={0}
            aria-valuemax={100}
            aria-valuenow={known ? pct : undefined}
        >
            <div className="progress_bar__fill" style={known ? { width: `${pct}%` } : undefined} />
        </div>
    );
}
