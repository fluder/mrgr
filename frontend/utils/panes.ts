// Pane widths (px). A side pane narrower than its minimum is closed: width 0, still mounted, opened
// again with the grip of its divider. The main pane (task, board, diff, editor) is never closed.
export const AGENT_PANE_MIN_PX = 340; // the composer's row of controls still fits on one line
export const LIST_MIN_PX = 160; // file list, Review list, Team changes list
export const TEAM_LIST_MIN_PX = 160; // team list beside the chat
export const MAIN_MIN_PX = 360;
// How far a closed pane is pulled before it opens.
export const PULL_OPEN_PX = 24;

export const PHONE_QUERY = "(max-width: 768px)";

// The list and main pane of Code, Review and Team. A phone-wide window keeps its two plain minimums.
export function listSplitPanes() {
    const phone = window.matchMedia(PHONE_QUERY).matches;
    return {
        list: { minSize: LIST_MIN_PX, pinned: true, collapsible: !phone },
        main: { minSize: phone ? 200 : MAIN_MIN_PX },
    };
}
