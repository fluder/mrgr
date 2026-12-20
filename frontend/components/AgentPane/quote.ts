// Quoting chat text: the Markdown quote block for a selection, and the split of a message into plain and quoted parts.

const QUOTE_PREFIX = "> ";

// The prompt with the selection added as a quote block (every line prefixed with "> "): a newline before the block
// when the prompt has text, always a newline after it. `cursor` is the place right after the block.
export function appendQuote(prompt: string, selection: string): { text: string; cursor: number } {
    const lines = selection.replace(/\r\n?/g, "\n").replace(/^\n+|\n+$/g, "").split("\n");
    const block = lines.map(line => QUOTE_PREFIX + line).join("\n") + "\n";
    const text = (prompt ? prompt + "\n" : "") + block;
    return { text, cursor: text.length };
}

export type MessagePart = { quoted: boolean; text: string };

// Consecutive lines starting with "> " (or a bare ">", a quoted empty line) form one quoted part (prefix removed); the
// lines between them are plain parts. The line break next to a part belongs to the break between parts and is not kept
// in the text. A blank line right after a quote is only the separator and is dropped; a part with no text is not kept.
export function splitQuotes(text: string): MessagePart[] {
    const parts: MessagePart[] = [];
    for (const raw of text.replace(/\r\n?/g, "\n").split("\n")) {
        const quoted = raw.startsWith(QUOTE_PREFIX) || raw.trimEnd() === ">";
        const value = quoted ? raw.slice(QUOTE_PREFIX.length) : raw;
        const last = parts[parts.length - 1];
        if (last && last.quoted === quoted) last.text += "\n" + value;
        else parts.push({ quoted, text: value });
    }
    return parts
        .map((part, i) => i > 0 && parts[i - 1].quoted && !part.quoted ? { ...part, text: part.text.replace(/^\n/, "") } : part)
        .map(part => part.quoted ? { ...part, text: part.text.replace(/^\n+|\n+$/g, "") } : part)
        .filter((part, i, all) => part.text !== "" || (!part.quoted && i > 0 && i < all.length - 1));
}
