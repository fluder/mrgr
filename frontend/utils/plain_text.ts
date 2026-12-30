// Markdown -> plain text for short previews, where markup would show as typed.
const FENCE = /^\s*(```|~~~)/;
const HEADING = /^\s{0,3}#{1,6}(?:\s+|$)(.*?)(?:\s+#+)?\s*$/;
const RULE = /^\s{0,3}([-*_])(\s*\1){2,}\s*$/;
const LINE_MARKS = /^\s*(?:>\s*)*(?:[-*+]\s+(?:\[[ xX]\]\s+)?)?/;
const INLINE_CODE = /(`+)(.+?)\1/g;
const INLINE: [RegExp, string][] = [
    [/!\[([^\]]*)\]\([^)]*\)/g, "$1"],                              // image -> alt text
    [/\[([^\]]+)\]\([^)]*\)/g, "$1"],                               // link -> its text
    [/\*\*([^\s*](?:[^*]*?[^\s*])?)\*\*/g, "$1"],                   // **bold**
    [/(?<![\p{L}\p{N}_])__(\S(?:.*?\S)?)__(?![\p{L}\p{N}_])/gu, "$1"], // __bold__
    [/~~(\S(?:.*?\S)?)~~/g, "$1"],                                  // ~~strike~~
    [/\*(\S(?:[^*]*?\S)?)\*/g, "$1"],                               // *italic*
    [/(?<![\p{L}\p{N}_])_(\S(?:[^_]*?\S)?)_(?![\p{L}\p{N}_])/gu, "$1"], // _italic_, not snake_case
];

function stripInline(text: string): string {
    // Nested markers (**a *b* c**, ***both***) come off from the inside out.
    for (let i = 0; i < 3; i++) text = INLINE.reduce((s, [pattern, repl]) => s.replace(pattern, repl), text);
    return text;
}

// Code spans keep their content untouched.
function inlinePlain(line: string): string {
    // split() with two groups yields: text, backticks, code, text, ...
    const parts = line.split(INLINE_CODE);
    return parts.map((part, i) => i % 3 === 0 ? stripInline(part) : i % 3 === 2 ? part.trim() : "").join("");
}

// The text of a note without Markdown signs, starting at its first text that is not a heading.
// A note of headings only gives the headings. `fromStart` keeps the headings before that text.
export function markdownPreviewText(source: string, fromStart = false): string {
    const lines: { text: string; heading: boolean }[] = [];
    let inFence = false;
    for (let line of source.split(/\r?\n/)) {
        if (FENCE.test(line)) {
            inFence = !inFence;
            continue;
        }
        let heading = false;
        if (!inFence) {
            if (RULE.test(line)) line = "";
            const match = HEADING.exec(line);
            heading = !!match;
            line = inlinePlain(match ? match[1] : line.replace(LINE_MARKS, ""));
        }
        lines.push({ text: line.trim(), heading });
    }
    const first = fromStart ? 0 : lines.findIndex(line => line.text && !line.heading);
    return lines.slice(Math.max(first, 0))
        .map(line => line.text)
        .filter((text, i, all) => text || all[i - 1])
        .join("\n")
        .trim();
}
