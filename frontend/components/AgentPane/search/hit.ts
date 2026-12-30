import React from "react";
import type { SearchHit } from "./store";
import { holds } from "./text";

// Set around the row of the hit gone to.
export const HitContext = React.createContext<SearchHit | null>(null);

// For a folded part of a row: opens it when the hit gone to is in its `text`.
export function useOpenAtHit(text: string, isOpen: boolean, toggle: () => void) {
    const hit = React.useContext(HitContext);
    React.useEffect(() => {
        if (hit && !isOpen && holds(text, hit.query)) toggle();
    }, [hit?.serial]);
}

// The same for a part that is not a component of its own.
export function OpenAtHit(props: { text: string; isOpen: boolean; toggle: () => void }): null {
    useOpenAtHit(props.text, props.isOpen, props.toggle);
    return null;
}
