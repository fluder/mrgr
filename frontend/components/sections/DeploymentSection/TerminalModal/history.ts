import type { Terminal } from "@xterm/xterm";

// Lines the view keeps: enough for most of what the agent keeps (512 KB).
export const SCROLLBACK = 50000;
// Bytes kept to write the terminal again. More than that was seen live and needs no loading.
const KEPT_LIMIT = 4 * 1024 * 1024;

export function decodeOutput(encoded: string): Uint8Array {
    const binary = atob(encoded);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
    return bytes;
}

interface OlderOutput {
    text: string;
    start: number;
    more: boolean;
}

// Loads the output before what the terminal shows, when the user scrolls to its top.
export function createOutputHistory(
    term: Terminal,
    load: (before: number) => Promise<OlderOutput>,
    // Set while old output is written again, so that xterm's answers to it are not sent.
    setReplaying: (replaying: boolean) => void,
) {
    // Everything written, each with its position in the session's output.
    let kept: Array<{ pos: number; bytes: Uint8Array }> = [];
    let keptSize = 0;
    let more = true;
    let busy = false;
    let disposed = false;

    const trim = () => {
        while (keptSize > KEPT_LIMIT && kept.length > 1) keptSize -= kept.shift()!.bytes.length;
    };

    // `pos` is undefined with an agent that does not count its output: nothing can be asked then.
    const write = (bytes: Uint8Array, pos: number | undefined) => {
        term.write(bytes);
        if (pos === undefined) return;
        kept.push({ pos, bytes });
        keptSize += bytes.length;
        trim();
    };

    const clear = () => {
        kept = [];
        keptSize = 0;
        more = true;
    };

    // xterm cannot insert at the top: reset and write everything again. The reset (ESC c) and the
    // bytes go through xterm's write queue, so output already queued or arriving stays in order.
    const rewrite = (done: () => void) => {
        let fromBottom = 0;
        term.write("", () => {
            fromBottom = term.buffer.active.baseY - term.buffer.active.viewportY;
            setReplaying(true);
        });
        term.write("\x1bc");
        for (const chunk of kept) term.write(chunk.bytes);
        term.write("", () => {
            term.scrollToLine(term.buffer.active.baseY - fromBottom);
            setReplaying(false);
            done();
        });
    };

    const loadOlder = async () => {
        const buffer = term.buffer.active;
        // Full screen programs have their own screen; a full view would drop the older lines at once.
        if (busy || !more || !kept.length || kept[0].pos <= 0 || buffer.type === "alternate") return;
        if (buffer.viewportY > 0 || buffer.length >= SCROLLBACK + term.rows) return;
        busy = true;
        const before = kept[0].pos;
        try {
            const older = await load(before);
            // Dropped meanwhile, or a full screen program started: ask again at the next scroll.
            if (disposed || kept[0]?.pos !== before || (term.buffer.active.type as string) === "alternate") {
                busy = false;
                return;
            }
            more = older.more;
            const bytes = decodeOutput(older.text);
            if (!bytes.length) {
                busy = false;
                return;
            }
            kept.unshift({ pos: older.start, bytes });
            keptSize += bytes.length;
            rewrite(() => {
                trim();
                busy = false;
            });
        } catch (error) {
            console.warn("Could not load older terminal output", error);
            busy = false;
        }
    };

    // Arriving at the top; a view without scroll lines has no such event, the wheel covers it.
    const scrollDispose = term.onScroll(() => {
        if (term.buffer.active.baseY > 0) void loadOlder();
    });

    return {
        write,
        clear,
        loadOlder,
        dispose: () => {
            disposed = true;
            scrollDispose.dispose();
        },
    };
}
