import React, { useLayoutEffect, useRef } from "react";

// A long first tag is shortened no further than this (in rem).
const MIN_TAG = 5;
// And this far only when the row would stick out otherwise.
const LAST_TAG = 3;
// Its width in a row that has to wrap the title anyway (in rem).
const WRAPPED_TAG = 8;
// The least share of the row a title that is cut even without tags keeps.
const CUT_TITLE_SHARE = 0.4;

// Shows the first tag and "+N" for the rest at least, and as many as the row takes without getting higher.
// When not even the first one fits: a long name is shortened, then the title wraps to a second line, then the
// holder tag gives way, then the task id (its end, or all of it). The title is cut only at its two lines. Returns a function that undoes it all.
function fit(box: HTMLElement): () => void {
    const row = box.parentElement!;
    const title = row.querySelector<HTMLElement>(".team_section__row_title")!;
    const holder = row.querySelector<HTMLElement>(".team_section__tag--holder");
    const id = row.querySelector<HTMLElement>(".team_section__row_id")!;
    const more = box.lastElementChild as HTMLElement;
    const chips = Array.from(box.children).slice(0, -1) as HTMLElement[];
    const first = chips[0];
    const reset = () => {
        first.style.maxWidth = "";
        if (holder) holder.hidden = false;
        id.classList.remove("team_section__row_id--short");
        id.hidden = false;
    };
    reset();
    box.hidden = true;
    const rowHeight = row.offsetHeight;
    const clipped = title.scrollHeight > title.clientHeight;
    box.hidden = false;

    const show = (shown: number) => {
        chips.forEach((chip, i) => { chip.hidden = i >= shown; });
        more.hidden = shown === chips.length;
        more.textContent = `+${chips.length - shown}`;
    };
    // Nothing sticks out, into the row's right padding either (scrollWidth doesn't tell that).
    const inside = () => {
        const edge = row.getBoundingClientRect().left + row.clientLeft + row.clientWidth - parseFloat(getComputedStyle(row).paddingRight);
        return Array.from(row.children as HTMLCollectionOf<HTMLElement>).every(x => x.hidden || x.getBoundingClientRect().right <= edge + 0.5);
    };
    // The title is whole (or, when it is cut anyway, still wide enough) and all is inside.
    const room = () => inside()
        && (clipped ? title.clientWidth >= row.clientWidth * CUT_TITLE_SHARE : title.scrollHeight <= title.clientHeight);
    // As many whole names as fit in the given height, at least `least`.
    const showWhole = (height: number, least: number) => {
        for (let shown = chips.length; shown >= least; shown--) {
            show(shown);
            if (room() && row.offsetHeight <= height) return true;
        }
        return false;
    };

    // A title that is already cut gets no more than one tag.
    if (!clipped && showWhole(rowHeight, 1)) return reset;
    show(1);
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    const natural = first.getBoundingClientRect().width;
    const min = Math.min(natural, MIN_TAG * rem);
    // The widest first tag, from `from` down to `least`, that satisfies `ok`.
    const shorten = (from: number, ok: () => boolean, least = min) => {
        for (let width = from; ; width = Math.max(least, width - rem / 2)) {
            first.style.maxWidth = `${width}px`;
            if (ok()) return true;
            if (width <= least) return false;
        }
    };
    if (!clipped && shorten(natural, () => room() && row.offsetHeight <= rowHeight)) return reset;
    const wrapped = Math.min(natural, WRAPPED_TAG * rem);
    let fitted = shorten(wrapped, room);
    if (!fitted && holder) {
        holder.hidden = true;
        fitted = shorten(wrapped, room);
    }
    if (!fitted) {
        id.classList.add("team_section__row_id--short");
        shorten(wrapped, room);
    }
    const last = Math.min(natural, LAST_TAG * rem);
    if (!inside() && !shorten(min, inside, last)) {
        id.hidden = true;
        // The name gets back what the id gave up.
        if (!shorten(wrapped, room)) shorten(min, inside, last);
    }
    // The second line may have room for more names.
    if (!clipped && first.getBoundingClientRect().width >= natural) showWhole(row.offsetHeight, 2) || show(1);
    return reset;
}

// A task's tags on its board row.
export function RowTags(props: { taskId: string; tags: string[] }) {
    const ref = useRef<HTMLSpanElement>(null);
    // Every render: the row's other content may have changed. Before paint, so nothing is seen to move.
    useLayoutEffect(() => {
        const box = ref.current!;
        const row = box.parentElement!;
        let width = row.clientWidth;
        let undo = fit(box);
        const observer = new ResizeObserver(() => {
            if (row.clientWidth === width) return;
            width = row.clientWidth;
            undo = fit(box);
        });
        observer.observe(row);
        return () => {
            observer.disconnect();
            undo();
        };
    });
    return (
        <span ref={ref} className="team_section__row_tags" title={props.tags.join(", ")} data-testid={`task-tags-${props.taskId}`}>
            {props.tags.map(tag => <span key={tag} className="team_section__tag team_section__tag--muted team_section__tag--label">{tag}</span>)}
            <span className="team_section__tag team_section__tag--muted team_section__tag--label" />
        </span>
    );
}
