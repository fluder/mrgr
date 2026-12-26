// Rehype plugin: a picture never shares a line with text. Pictures that follow one another are collected into
// one `span.markdown__images` (a wrapping row of its own); the line break or spaces that stood between the row and
// the text are dropped, so no empty line appears where the text keeps line breaks (pre-wrap).

type Node = { type: string; tagName?: string; value?: string; properties?: Record<string, unknown>; children?: Node[] };

const INLINE_WRAPPERS = ["a", "em", "strong", "del"];
const isBlank = (n: Node) => n.type === "text" && /^[ \t\r\n]*$/.test(n.value!);
const isBreak = (n: Node) => n.type === "element" && n.tagName === "br";

// An image, or a link / emphasis that holds nothing but images.
function isPicture(n: Node): boolean {
    if (n.type !== "element") return false;
    if (n.tagName === "img") return true;
    if (!INLINE_WRAPPERS.includes(n.tagName!)) return false;
    const content = n.children!.filter(c => !isBlank(c) && !isBreak(c));
    return content.length > 0 && content.every(isPicture);
}

function groupPictures(node: Node) {
    const children = node.children;
    if (!children) return;
    if (!isPicture(node)) children.forEach(groupPictures);
    else return;
    if (!children.some(isPicture)) return;
    const out: Node[] = [];
    let row: Node[] | null = null;
    let afterRow = false;  // the next text starts right after a row
    for (const child of children) {
        if (isPicture(child)) {
            if (!row) {
                // The break before the row: a row starts a new line by itself.
                while (out.length && isBlank(out[out.length - 1])) out.pop();
                if (out.length && isBreak(out[out.length - 1])) out.pop();
                const last = out[out.length - 1];
                if (last?.type === "text") out[out.length - 1] = { ...last, value: last.value!.replace(/[ \t]*\n?[ \t]*$/, "") };
                row = [];
                out.push({ type: "element", tagName: "span", properties: { className: ["markdown__images"] }, children: row });
            }
            row.push(child);
            afterRow = true;
        } else if (row && (isBlank(child) || isBreak(child))) {
            continue;  // between two pictures, or right after the last one
        } else {
            row = null;
            out.push(afterRow && child.type === "text" ? { ...child, value: child.value!.replace(/^[ \t]*\n?[ \t]*/, "") } : child);
            afterRow = false;
        }
    }
    node.children = out;
}

export function rehypeImageRows() {
    return (tree: any) => groupPictures(tree);
}
