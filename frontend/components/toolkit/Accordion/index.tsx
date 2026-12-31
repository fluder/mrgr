import React, { useState, useRef, useEffect } from "react";
import { Clickable } from "@/components/toolkit/Clickable";
import "./s.accordion.css";
import { Icon } from "@/components/toolkit/Icon";


// Fallback until the real header is measured (2.5rem at the default scale).
const HEADER_SIZE_FALLBACK = 40;
// Same condition as the collapsed-at-bottom CSS (s.accordion.css).
const PORTRAIT_QUERY = "(orientation: portrait)";

export interface AccordionItem {
    header: string;
    headerSlot?: React.ReactNode;
    content: React.ReactNode;
    controls?: React.ReactNode;
    headerClassName?: string;
}

interface AccordionProps {
    items: AccordionItem[];
    defaultOpenIndex?: number;
    openIndex?: number;
    onOpenChange?: (index: number) => void;
    direction?: "vertical" | "horizontal";
    // Portrait, vertical only: the open section goes first, collapsed headers sit at the bottom (near the thumbs).
    collapsedAtBottom?: boolean;
    // Exactly two sections: a tap on the open header closes it and opens the other one (with one or three+
    // sections a tap only toggles its own section, as before).
    swapWhenTwo?: boolean;
}

export function Accordion({ items, defaultOpenIndex = 0, openIndex: controlledIndex, onOpenChange, direction = "vertical", collapsedAtBottom = false, swapWhenTwo = false }: AccordionProps) {
    const [internalIndex, setInternalIndex] = useState(defaultOpenIndex);
    const openIndex = controlledIndex !== undefined ? controlledIndex : internalIndex;

    const [animating, setAnimating] = useState(false);
    const animTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

    const handleTabClick = (clicked: number) => {
        // Collapsed-at-bottom layout (portrait): the open section sits on top, so its header can't reach the
        // others with a tap; tapping it opens the next section instead (the other one, with two).
        const swaps = collapsedAtBottom && direction === "vertical" && items.length > 1
            && clicked === openIndex && window.matchMedia(PORTRAIT_QUERY).matches;
        const swapsPair = swapWhenTwo && items.length === 2 && clicked === openIndex;
        const i = swaps || swapsPair ? (clicked + 1) % items.length : clicked;
        if (controlledIndex === undefined) setInternalIndex(i);
        onOpenChange?.(i);
        setAnimating(true);
        if (animTimerRef.current) clearTimeout(animTimerRef.current);
        animTimerRef.current = setTimeout(() => setAnimating(false), 90);
    };

    const accordionRef = useRef<HTMLDivElement>(null);
    const [contentSize, setContentSize] = useState(0);
    // The header height follows the UI scale (rem), so it is measured, not a fixed px.
    const [headerSize, setHeaderSize] = useState(HEADER_SIZE_FALLBACK);

    useEffect(() => {
        const el = accordionRef.current;
        if (!el) return;
        const update = () => {
            const total = direction === "horizontal" ? el.clientWidth : el.clientHeight;
            const header = el.querySelector<HTMLElement>(".accordion__header");
            const rect = header?.getBoundingClientRect();
            const hs = rect ? (direction === "horizontal" ? rect.width : rect.height) : HEADER_SIZE_FALLBACK;
            setHeaderSize(hs);
            setContentSize(Math.max(0, total - items.length * hs));
        };
        update();
        const ro = new ResizeObserver(update);
        ro.observe(el);
        const first = el.querySelector(".accordion__header");
        if (first) ro.observe(first);
        return () => ro.disconnect();
    }, [items.length, direction]);

    useEffect(() => () => {
        if (animTimerRef.current) clearTimeout(animTimerRef.current);
    }, []);

    // Portrait collapsed-at-bottom: the headers of the closed sections sit under the open one, in the area the
    // fixed on-screen keyboard covers. Publish their total height so the keyboard can sit above them
    // (--accordion-bottom-headers, read in s.virtual_keyboard.css; it only applies in portrait).
    const bottomHeaders = collapsedAtBottom && direction === "vertical" ? Math.max(0, items.length - 1) * headerSize : 0;
    const style = { "--accordion-bottom-headers": `${bottomHeaders}px` } as React.CSSProperties;

    const cls = "accordion"
        + (direction === "horizontal" ? " accordion--horizontal" : "")
        + (collapsedAtBottom ? " accordion--collapsed_bottom" : "")
        + (animating ? " accordion--animating" : "");

    return (
        <div ref={accordionRef} className={cls} style={style}>
            {items.map((item, i) => {
                const isOpen = i === openIndex;
                const contentStyle = direction === "horizontal"
                    ? { width: isOpen ? contentSize : 0 }
                    : { height: isOpen ? contentSize : 0 };
                return (
                    <div key={i} className={"accordion__section" + (isOpen ? " active" : "")}>
                        <Clickable captureTouch onClick={() => handleTabClick(i)}>
                            <button className={"accordion__header" + (item.headerClassName ? " " + item.headerClassName : "")}>
                                <span className="accordion__chevron"><Icon name="chevron-right" line /></span>
                                {item.header}
                                {item.headerSlot && (
                                    <span className="accordion__header_slot" onClick={(e) => e.stopPropagation()} onTouchStart={(e) => e.stopPropagation()} onTouchEnd={(e) => e.stopPropagation()}>
                                        {item.headerSlot}
                                    </span>
                                )}
                                {item.controls && (
                                    <span className="accordion__controls" onClick={(e) => e.stopPropagation()} onTouchStart={(e) => e.stopPropagation()} onTouchEnd={(e) => e.stopPropagation()}>
                                        {item.controls}
                                    </span>
                                )}
                            </button>
                        </Clickable>
                        <div className="accordion__content" style={contentStyle}>
                            {item.content}
                        </div>
                    </div>
                );
            })}
        </div>
    );
}
