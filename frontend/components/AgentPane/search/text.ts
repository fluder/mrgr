// Matching as the agent does it: lower case on both sides, any run of spaces and line breaks is one space, ends trimmed.
export const normalQuery = (text: string) => text.toLowerCase().replace(/\s+/g, " ").trim();

export const holds = (text: string, query: string) => {
    const wanted = normalQuery(query);
    return !!wanted && text.toLowerCase().replace(/\s+/g, " ").includes(wanted);
};

const BLOCKS = "p, div, li, pre, tr, td, th, dt, dd, h1, h2, h3, h4, h5, h6, blockquote";
// Not the row's text: its heading (but a notice's header is part of the message) and our own buttons.
const SKIPPED = ".agent_pane__item_label, .agent_pane__collapse_btn, .copy_button";

function shownText(node: Node): boolean {
    const el = node.parentElement;
    if (!el) return false;
    return !el.closest(SKIPPED) || !!el.closest('[data-testid$="notice-toggle"]');
}

// The places of `query` in what a row shows, also across elements.
export function matchRanges(row: Element, query: string): Range[] {
    const wanted = normalQuery(query);
    if (!wanted) return [];
    let text = "";
    const places: ([Text, number] | null)[] = [];  // the node and offset of each letter; null: a break between elements
    const add = (letter: string, place: [Text, number] | null) => {
        if (letter === " " && text.endsWith(" ")) return;
        text += letter;
        places.push(place);
    };
    const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT);
    let block: Element | null = null;
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        if (node instanceof Element) {
            if (node.tagName === "BR") add(" ", null);
            continue;
        }
        if (!(node instanceof Text) || !shownText(node)) continue;
        const own = node.parentElement!.closest(BLOCKS);
        if (own !== block) add(" ", null);
        block = own;
        for (let i = 0; i < node.data.length; i++) add(/\s/.test(node.data[i]) ? " " : node.data[i].toLowerCase()[0], [node, i]);
    }
    const ranges: Range[] = [];
    for (let at = text.indexOf(wanted); at >= 0; at = text.indexOf(wanted, at + wanted.length)) {
        const from = places[at], to = places[at + wanted.length - 1];
        if (!from || !to) continue;
        const range = document.createRange();
        range.setStart(from[0], from[1]);
        range.setEnd(to[0], to[1] + 1);
        ranges.push(range);
    }
    return ranges;
}
