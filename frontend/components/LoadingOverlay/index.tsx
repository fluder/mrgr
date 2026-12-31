import React from "react";
import "./s.loading_overlay.css";

export const LoadingOverlay = ({ text }: { text?: string }) => (
    <div className="loading_overlay">
        <span className="loading_overlay__spinner" />
        {text && <span className="loading_overlay__text" role="status">{text}</span>}
    </div>
);
