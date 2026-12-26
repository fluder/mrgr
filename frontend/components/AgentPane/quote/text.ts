// Quoting chat text: Markdown quote lines in a prompt draft, and the split of a message into plain and quoted parts.

const QUOTE_PREFIX = "> ";

// A selection as it is kept while it waits over the input.
export const trimQuote = (selection: string) => selection.replace(/\r\n?/g, "\n").replace(/^\n+|\n+$/g, "");

// A prompt draft is one string, as it is sent: the quote blocks first, then the typed text. A blank line keeps two
// quotes apart.
export function joinDraft(quotes: string[], text: string): string {
    return quotes.map(quote => quote.split("\n").map(line => QUOTE_PREFIX + line).join("\n") + "\n").join("\n") + text;
}

// The parts of a draft: `quotes` are the ones put over the input. A draft that no longer starts with them (sent, changed
// elsewhere, or loaded without them) is all typed text.
export function splitDraft(draft: string, quotes: string[]): { quotes: string[]; text: string } {
    const prefix = joinDraft(quotes, "");
    return prefix && draft.startsWith(prefix) ? { quotes, text: draft.slice(prefix.length) } : { quotes: [], text: draft };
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
