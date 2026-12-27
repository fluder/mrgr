/** `list` with the item at `from` moved to `to`. */
export function moveItem<T>(list: T[], from: number, to: number): T[] {
    const next = [...list];
    next.splice(to, 0, ...next.splice(from, 1));
    return next;
}

/** `items` in the saved order; items the order does not name (new ones) keep their place at the end. */
export function sortByOrder<T extends { id: string }>(items: T[], order: string[] | undefined): T[] {
    if (!order?.length) return items;
    const rank = new Map(order.map((id, i) => [id, i]));
    return [...items].sort((a, b) => (rank.get(a.id) ?? order.length) - (rank.get(b.id) ?? order.length));
}

/** The order to save after a move among the `shown` ids; saved ids not shown now are kept. */
export function movedOrder(saved: string[], shown: string[], from: number, to: number): string[] {
    const onScreen = new Set(shown);
    return [...moveItem(shown, from, to), ...saved.filter(id => !onScreen.has(id))];
}
