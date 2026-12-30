import React from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import { t } from "@/i18n";
import { useOpenAtHit } from "./search/hit";

// A folded part shows FOLD_LINES lines; a text of up to one line more stays whole, folding it would save nothing.
const FOLD_LINES = 2;

// Set around a chat row whose long parts fold. The owner keeps what was opened by hand, by "<row>/<part>".
export const FoldContext = React.createContext<{ row: string; open: Set<string>; toggle: (key: string) => void } | null>(null);

// A quote or an answered question: folds where the row allows it, elsewhere shows as it is.
export function Folded(props: { part: string; text: string; children: React.ReactNode }) {
    const fold = React.useContext(FoldContext);
    if (!fold) return <>{props.children}</>;
    const key = `${fold.row}/${props.part}`;
    return <FoldedPart text={props.text} isOpen={fold.open.has(key)} toggle={() => fold.toggle(key)}>{props.children}</FoldedPart>;
}

function FoldedPart(props: { text: string; isOpen: boolean; toggle: () => void; children: React.ReactNode }) {
    const rootRef = React.useRef<HTMLDivElement>(null);
    const contentRef = React.useRef<HTMLDivElement>(null);
    const buttonRef = React.useRef<HTMLButtonElement>(null);
    const closedAt = React.useRef<number | null>(null);  // where the button was, closing a part that starts above the view
    const [long, setLong] = React.useState(false);
    // Before the paint, so the list never shows nor places the row at its full height.
    React.useLayoutEffect(() => {
        const el = contentRef.current!;
        const measure = () => {
            // Hidden, or folded: folded it has no gaps between its blocks, so its height says nothing about the open one.
            if (!el.offsetHeight || el.parentElement!.classList.contains("folded__clip")) return;
            const lh = parseFloat(getComputedStyle(el).lineHeight) || 19.5;
            setLong(el.offsetHeight > lh * (FOLD_LINES + 1) + 2);
        };
        measure();
        const ro = new ResizeObserver(measure);
        ro.observe(el);
        return () => ro.disconnect();
    }, [props.text]);
    useOpenAtHit(props.text, props.isOpen, props.toggle);
    // Closed from below its start, the text under it would run up past the view: the button stays where it was.
    React.useLayoutEffect(() => {
        const at = closedAt.current, button = buttonRef.current;
        closedAt.current = null;
        const scroller = rootRef.current?.closest(".virtual_list__scroller");
        if (at !== null && button && scroller) scroller.scrollTop += button.getBoundingClientRect().top - at;
    }, [props.isOpen]);
    const toggle = () => {
        const scroller = rootRef.current?.closest(".virtual_list__scroller");
        if (props.isOpen && scroller && rootRef.current!.getBoundingClientRect().top < scroller.getBoundingClientRect().top) {
            closedAt.current = buttonRef.current!.getBoundingClientRect().top;
        }
        props.toggle();
    };
    return (
        <div ref={rootRef} className={`folded${long && props.isOpen ? " folded--open" : ""}`}>
            <div className={long && !props.isOpen ? "folded__clip" : undefined} style={{ "--fold-lines": FOLD_LINES } as React.CSSProperties}>
                <div ref={contentRef} className="folded__content">{props.children}</div>
            </div>
            {long && (
                <Clickable onClick={toggle}>
                    <button ref={buttonRef} type="button" className="agent_pane__collapse_btn" aria-expanded={props.isOpen} data-keeps-keyboard>
                        {t(props.isOpen ? "agent_pane_show_less" : "agent_pane_show_more")}
                    </button>
                </Clickable>
            )}
        </div>
    );
}

const HOLD_MS = 500;  // the list has placed its rows again well within this
const INPUTS = ["wheel", "touchstart", "pointerdown", "keydown"];  // the user moves on: the list is theirs again

// Around a question's card: answered, it gets short under the reader. In a list scrolled up, what is below it stays
// where it was and the card stays in view. A list at its end follows the end as ever, and a card that runs on below
// the view keeps its top.
export class HoldBelow extends React.Component<{ answered: boolean; children: React.ReactNode }> {
    private root = React.createRef<HTMLDivElement>();
    private release = () => {};

    getSnapshotBeforeUpdate(before: { answered: boolean }) {
        const card = this.root.current;
        if (before.answered || !this.props.answered || !card) return null;
        const scroller = card.closest<HTMLElement>(".virtual_list__scroller");
        const row = card.closest<HTMLElement>(".virtual_list__row")?.parentElement;  // the list's own box of the row
        if (!scroller || !row || scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop <= 4) return null;
        const view = scroller.getBoundingClientRect(), box = card.getBoundingClientRect();
        if (box.bottom > view.bottom) return null;
        // What is under the card: the next row, for the last one the end of its own.
        const next = row.nextElementSibling;
        const place = () => next?.isConnected ? next.getBoundingClientRect().top : row.getBoundingClientRect().bottom;
        return { scroller, place, at: place(), seen: box.bottom > view.top };
    }

    componentDidUpdate(_props: unknown, _state: unknown, held: ReturnType<HoldBelow["getSnapshotBeforeUpdate"]>) {
        if (!held) return;
        this.release();
        const { scroller, place, at, seen } = held;
        const hold = () => {
            let by = place() - at;
            // A short rest of the view above what is held: the card comes down to its top instead of leaving it.
            if (seen && this.root.current) by = Math.min(by, this.root.current.getBoundingClientRect().top - scroller.getBoundingClientRect().top);
            if (Math.abs(by) >= 1) scroller.scrollTop += by;
        };
        // The list moves its rows after it has measured the shorter one: corrected at that change, before the paint.
        const observer = new MutationObserver(hold);
        observer.observe(scroller, { subtree: true, attributes: true, attributeFilter: ["style"] });
        const timer = window.setTimeout(() => this.release(), HOLD_MS);
        const release = () => this.release();
        INPUTS.forEach(type => scroller.addEventListener(type, release, { passive: true }));
        this.release = () => {
            observer.disconnect();
            window.clearTimeout(timer);
            INPUTS.forEach(type => scroller.removeEventListener(type, release));
        };
    }

    componentWillUnmount() {
        this.release();
    }

    render() {
        return <div ref={this.root}>{this.props.children}</div>;
    }
}
