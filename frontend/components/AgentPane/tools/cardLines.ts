import { autorun } from "mobx";
import { Terminal, type IBufferCell } from "@xterm/xterm";
import type { TerminalSessionStore } from "@/app_store/agent/TerminalSession.generated";
import { ansiToHtml } from "@/utils/ansi";

export const CARD_LINES = 8;

export function logLine(line: string): string {
    // A progress line rewrites itself after "\r": only its last state shows.
    return ansiToHtml(line.replace(/[\r\n]+$/, "").split("\r").pop() ?? "");
}

// The SGR codes of a cell's colours.
function codes(cell: IBufferCell): string {
    const rgb = (c: number) => `2;${(c >> 16) & 255};${(c >> 8) & 255};${c & 255}`;
    let sgr = "0";
    if (cell.isBold()) sgr += ";1";
    if (cell.isDim()) sgr += ";2";
    if (!cell.isFgDefault()) sgr += `;38;${cell.isFgRGB() ? rgb(cell.getFgColor()) : `5;${cell.getFgColor()}`}`;
    if (!cell.isBgDefault()) sgr += `;48;${cell.isBgRGB() ? rgb(cell.getBgColor()) : `5;${cell.getBgColor()}`}`;
    return `\x1b[${sgr}m`;
}

function screenLines(term: Terminal, cursor: boolean): string[] {
    const buffer = term.buffer.active;
    const cursorRow = buffer.baseY + buffer.cursorY;
    let end = buffer.length - 1;
    while (end > cursorRow && !buffer.getLine(end)?.translateToString(true)) end--;
    const lines: string[] = [];
    for (let y = Math.max(0, end - CARD_LINES + 1); y <= end; y++) {
        const line = buffer.getLine(y);
        if (!line) continue;
        const atCursor = cursor && y === cursorRow ? buffer.cursorX : -1;
        const width = Math.max(line.translateToString(true).length, atCursor + 1);
        let text = "";
        let last = "";
        for (let x = 0; x < Math.min(width, line.length); x++) {
            const cell = line.getCell(x);
            if (!cell || cell.getWidth() === 0) continue;  // the second half of a wide character
            const sgr = codes(cell);
            if (sgr !== last) text += last = sgr;
            text += x === atCursor && !cell.getChars().trim() ? "\u258b" : cell.getChars() || " ";
        }
        lines.push(ansiToHtml(text));
    }
    return lines;
}

// Reads a terminal's tail into a terminal of its own that is never put on the page: it only works out
// the lines, at the real terminal's size, and sends nothing back.
export function watchTerminal(session: TerminalSessionStore, show: (lines: string[]) => void): () => void {
    const term = new Terminal({ cols: session.cols, rows: session.rows, scrollback: CARD_LINES, allowProposedApi: true });
    let seenSeq = 0;
    let stopped = false;
    const stop = autorun(() => {
        if (term.cols !== session.cols || term.rows !== session.rows) term.resize(session.cols, session.rows);
        // As in TerminalModal: output_chunks is a trimmed tail, output_seq counts every chunk.
        const chunks = session.output_chunks;
        if (session.output_seq < seenSeq) seenSeq = 0;
        const fresh = Math.min(session.output_seq - seenSeq, chunks.length);
        seenSeq = session.output_seq;
        for (const encoded of chunks.slice(chunks.length - fresh)) {
            term.write(Uint8Array.from(atob(encoded), c => c.charCodeAt(0)));
        }
        const alive = session.is_alive;
        term.write("", () => { if (!stopped) show(screenLines(term, alive)); });
    });
    return () => {
        stopped = true;
        stop();
        term.dispose();
    };
}
