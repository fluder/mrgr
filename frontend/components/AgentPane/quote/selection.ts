// The selected part of rendered Markdown, back as Markdown, so that its quote keeps the markup.

const BLOCK = /^(P|DIV|H[1-6]|UL|OL|LI|PRE|BLOCKQUOTE|TABLE|HR)$/;
const MARKS: Record<string, string> = { STRONG: "**", EM: "*", DEL: "~~" };

const isBreak = (node: Node | null) => !!node && (node.nodeName === "BR" || BLOCK.test(node.nodeName));

const inner = (node: Node): string => Array.from(node.childNodes, toMarkdown).join("");

const block = (text: string) => `\n\n${text}\n\n`;

function toMarkdown(node: Node): string {
    if (node.nodeType === Node.TEXT_NODE) {
        const text = (node.textContent ?? "").replace(/\s+/g, " ");
        if (text === " " && (isBreak(node.previousSibling) || isBreak(node.nextSibling))) return "";
        return node.previousSibling?.nodeName === "BR" ? text.trimStart() : text;
    }
    const el = node as Element;
    const tag = el.nodeName;
    if (tag === "BUTTON" || tag === "svg") return "";
    if (tag === "BR") return "\n";
    if (tag === "HR") return block("---");
    if (tag === "IMG") return el.getAttribute("alt") ?? "";
    if (tag === "PRE") return block("```\n" + (el.textContent ?? "").replace(/\n$/, "") + "\n```");
    if (tag === "CODE") return el.textContent ? "`" + el.textContent + "`" : "";
    if (tag === "A") {
        const text = inner(el), href = el.getAttribute("href");
        return href && text && text !== href ? `[${text}](${href})` : text;
    }
    if (MARKS[tag]) return inner(el).replace(/^(\s*)([\s\S]*?)(\s*)$/, (_, a, text, b) => text ? a + MARKS[tag] + text + MARKS[tag] + b : a + b);
    if (/^H[1-6]$/.test(tag)) return block("#".repeat(Number(tag[1])) + " " + inner(el).trim());
    if (tag === "UL" || tag === "OL") {
        const start = Number(el.getAttribute("start") ?? 1);
        return block(Array.from(el.children, (item, i) => {
            const mark = tag === "OL" ? `${start + i}. ` : "- ";
            return mark + inner(item).trim().replace(/\n{2,}/g, "\n").replace(/\n/g, "\n" + " ".repeat(mark.length));
        }).join("\n"));
    }
    if (tag === "BLOCKQUOTE") return block(inner(el).trim().replace(/^/gm, "> "));
    if (tag === "TABLE") {
        const rows = Array.from(el.querySelectorAll("tr"), tr => Array.from(tr.children, cell => inner(cell).trim()));
        const line = (cells: string[]) => `| ${cells.join(" | ")} |`;
        return rows.length ? block([line(rows[0]), line(rows[0].map(() => "---")), ...rows.slice(1).map(line)].join("\n")) : "";
    }
    return BLOCK.test(tag) ? block(inner(el).trim()) : inner(el);
}

// The text to quote for a selected range: Markdown where it touches rendered Markdown, else `plain`.
export function quotedSelection(range: Range, plain: string): string {
    const common = range.commonAncestorContainer;
    let el = common instanceof Element ? common : common.parentElement;
    const rendered = el?.closest(".markdown");
    let part: Node = range.cloneContents();
    if (!rendered && !(part as DocumentFragment).querySelector(".markdown")) return plain;
    // Elements around the whole selection (bold, a list, a code block) are not part of the copy: put them back.
    for (; rendered && el && el !== rendered; el = el.parentElement) {
        // A piece of one line of text is no list, heading or quote of its own.
        if (common.nodeType === Node.TEXT_NODE && /^(UL|OL|LI|H[1-6]|BLOCKQUOTE|TABLE|TBODY|THEAD|TR)$/.test(el.nodeName)) continue;
        const around = el.cloneNode(false);
        around.appendChild(part);
        part = around;
    }
    return inner({ childNodes: [part] } as unknown as Node).replace(/\n{3,}/g, "\n\n").trim();
}
