import type React from "react";

// A plain mouse wheel over a horizontal strip scrolls it sideways.
export function scrollSideways(e: React.WheelEvent<HTMLElement>) {
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) e.currentTarget.scrollLeft += e.deltaY;
}
