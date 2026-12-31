import React from "react";
import "./s.icon.css";

// Shared line icon set (24x24 grid, 2px round stroke, currentColor). Size follows the surrounding
// font-size (1em) unless `size` (rem) is given; `line` keeps the line box of the text glyph it replaces. Add new icons to PATHS in the same style.
const PATHS = {
    users: <><circle cx="9" cy="8" r="3.5" /><path d="M2.5 20c0-3.6 2.9-6 6.5-6s6.5 2.4 6.5 6" /><path d="M15.5 4.7a3.5 3.5 0 0 1 0 6.6" /><path d="M18 14.3c2 .7 3.5 2.6 3.5 5.7" /></>,
    paperPlane: <><path d="M21 3L10.5 13.5" /><path d="M21 3l-6.5 18-4-7.5-7.5-4z" /></>,
    ban: <><circle cx="12" cy="12" r="9" /><path d="M5.6 5.6l12.8 12.8" /></>,
    "square-minus": <><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M8 12h8" /></>,
    paperclip: <path d="M21 11.5l-8.6 8.6a5.5 5.5 0 0 1-7.8-7.8l8.9-8.9a3.7 3.7 0 0 1 5.2 5.2l-8.9 8.9a1.8 1.8 0 0 1-2.6-2.6l8-8" />,
    file: <><path d="M6 3h8l5 5v13H6z" /><path d="M14 3v5h5" /></>,
    image: <><rect x="3" y="4" width="18" height="16" rx="2" /><circle cx="8.5" cy="9.5" r="1.5" /><path d="M21 16l-5-5-9 9" /></>,
    link: <><path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1.2 1.2" /><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1.2-1.2" /></>,
    pin: <><path d="M9 3h6l-1 6 3.5 3.5V14H6.5v-1.5L10 9z" fill="currentColor" /><path d="M12 14v7" /></>,
    pushpin: <><path d="M14.5 3.5l6 6-2 .5-4 4-.5 4-1.5 1.5-8-8L6 8l4-.5 4-4z" /><path d="M8.5 15.5L3.5 20.5" /></>,
    expand: <path d="M4 4l6 6M4 4v5M4 4h5M20 20l-6-6M20 20v-5M20 20h-5" />,
    monitor: <><rect x="3" y="4" width="18" height="12" rx="2" /><path d="M8 20h8M12 16v4" /></>,
    keyboard: <><rect x="2" y="6" width="20" height="12" rx="2" /><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10" /></>,
    terminal: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M7 10l3 2.5L7 15M12 15h5" /></>,
    refresh: <><path d="M20 12a8 8 0 1 1-2.5-5.8" /><path d="M20 4v5h-5" /></>,
    menu: <path d="M4 7h16M4 12h16M4 17h16" />,
    wrap: <><path d="M3 6h18M3 12h15a3 3 0 0 1 0 6h-5M3 18h5" /><path d="M16 15l-3 3 3 3" /></>,
    highlights: <><rect x="4" y="4" width="5" height="16" fill="currentColor" /><path d="M13 7h7M13 12h7M13 17h7" /></>,
    "arrow-left": <path d="M19 12H5M11 6l-6 6 6 6" />,
    "arrow-right": <path d="M5 12h14M13 6l6 6-6 6" />,
    "arrow-up": <path d="M12 19V5M6 11l6-6 6 6" />,
    "arrow-down": <path d="M12 5v14M6 13l6 6 6-6" />,
    "chevron-up": <path d="M6 15l6-6 6 6" />,
    "chevron-down": <path d="M6 9l6 6 6-6" />,
    "chevron-left": <path d="M15 6l-6 6 6 6" />,
    "chevron-right": <path d="M9 6l6 6-6 6" />,
    x: <path d="M6 6l12 12M18 6L6 18" />,
    check: <path d="M5 12.5l4.5 4.5L19 7.5" />,
    warning: <><path d="M12 3.5L2.5 20h19z" /><path d="M12 10v4.5" /><path d="M12 17.5v.01" /></>,
    info: <><circle cx="12" cy="12" r="9" /><path d="M12 11v5" /><path d="M12 7.5v.01" /></>,
    edit: <><path d="M4 20h4L19 9a2.8 2.8 0 0 0-4-4L4 16z" /><path d="M13.5 6.5l4 4" /></>,
    flag: <><path d="M5 21V4" /><path d="M5 4h12l-2 4 2 4H5" /></>,
    undo: <><path d="M9 14L4 9l5-5" /><path d="M4 9h10a6 6 0 0 1 0 12h-3" /></>,
    reset: <><path d="M4 12a8 8 0 1 1 2.5 5.8" /><path d="M4 20v-5h5" /></>,
    gear: <><circle cx="12" cy="12" r="3" /><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3h.1a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9v.1a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z" /></>,
    sum: <path d="M18 7V4H6l8 8-8 8h12v-3" />,
    mail: <><rect x="3" y="5" width="18" height="14" rx="2" /><path d="M3 7l9 6 9-6" /></>,
    pause: <path d="M8 5v14M16 5v14" />,
    play: <path d="M7 4.5l12 7.5-12 7.5z" />,
    stop: <rect x="6" y="6" width="12" height="12" rx="1.5" />,
    enter: <><path d="M20 5v7a3 3 0 0 1-3 3H5" /><path d="M10 10l-5 5 5 5" /></>,
    tab: <><path d="M3 12h15M13 7l5 5-5 5" /><path d="M21 5v14" /></>,
    branch: <><circle cx="6" cy="5" r="2" /><circle cx="6" cy="19" r="2" /><circle cx="18" cy="8" r="2" /><path d="M6 7v10" /><path d="M18 10c0 4-6 3-12 7" /></>,
    back: <path d="M15 5l-8 7 8 7z" />,
    home: <circle cx="12" cy="12" r="7" />,
    recents: <rect x="5" y="5" width="14" height="14" rx="2" />,
    browser: <><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="4" /></>,
    service: <><rect x="3" y="4" width="18" height="6" rx="1.5" /><rect x="3" y="14" width="18" height="6" rx="1.5" /><path d="M7 7v.01M7 17v.01" /></>,
    more: <path d="M5 12h.01M12 12h.01M19 12h.01" strokeWidth="3" />,
    table: <><rect x="3" y="4" width="18" height="16" rx="2" /><path d="M3 10h18M12 10v10" /></>,
    hash: <path d="M9.5 4l-2 16M16.5 4l-2 16M4.5 9h16M3.5 15h16" />,
    at: <><circle cx="12" cy="12" r="4" /><path d="M16 8v5.5a2.5 2.500 0 0 0 5 0V12a9 9 0 1 0-3.6 7.2" /></>,
    record: <circle cx="12" cy="12" r="8" fill="currentColor" />,
    backspace: <><path d="M9 5h12v14H9l-6-7z" /><path d="M12 9l6 6M18 9l-6 6" /></>,
    shift: <path d="M12 4l-8 8h4v7h8v-7h4z" />,
    "shift-on": <path d="M12 4l-8 8h4v7h8v-7h4z" fill="currentColor" />,
    "caps-lock": <><path d="M12 3l-8 8h4v5h8v-5h4z" fill="currentColor" /><path d="M8 20h8" /></>,
    quote: <><path d="M10 7H5v6h5v-2" /><path d="M10 7v6c0 2.5-1.5 4-4 4.500" /><path d="M19 7h-5v6h5v-2" /><path d="M19 7v6c0 2.5-1.5 4-4 4.500" /></>,
    "in-chat": <><path d="M4 4h16v13H10l-6 4z" /><path d="M8.5 10.5h7M13 8l2.5 2.5L13 13" /></>,
} satisfies Record<string, React.ReactNode>;

export type IconName = keyof typeof PATHS;

export function Icon(props: { name: IconName; size?: number; className?: string; line?: boolean }) {
    const style = props.size ? { width: `${props.size}rem`, height: `${props.size}rem` } : undefined;
    return (
        <svg className={"icon" + (props.line ? " icon--line" : "") + (props.className ? " " + props.className : "")} style={style} viewBox="0 0 24 24" fill="none"
             stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" data-icon={props.line ? props.name : undefined} aria-hidden>
            {PATHS[props.name]}
        </svg>
    );
}
