import { listSegment, wrapEntity } from "./entity";

export interface JsonPatchOp {
    op: "add" | "remove" | "replace" | "move" | "copy" | "test";
    path: string;
    value?: any;
    from_path?: string | null;
}

function unescapeSegment(segment: string): string {
    return segment.replace(/~1/g, "/").replace(/~0/g, "~");
}

function splitPointer(pointer: string): string[] {
    if (pointer === "") return [];
    return pointer.split("/").slice(1).map(unescapeSegment);
}

function resolveParent(root: any, segments: string[]): { parent: any; key: string } {
    let node = root;
    for (let i = 0; i < segments.length - 1; i++) {
        node = node?.[segments[i]];
    }
    return { parent: node, key: segments[segments.length - 1] };
}

// The chainPath of the value at `segments` under `root`. `root` is always the Store
// instance applyPatch() was called on, and chainPaths only ever grow by appending (see
// each *.generated.ts constructor) -- so it is root._chainPath plus this op's own path
// segments, except that a list item is named by listSegment(): "@<key>" for a keyed
// model, else its index.
function chainPathAt(root: any, segments: string[]): string[] {
    let node = root;
    const path: string[] = [...(root._chainPath ?? [])];
    for (const seg of segments) {
        if (Array.isArray(node)) {
            const idx = Number(seg);
            node = node[idx];
            path.push(listSegment(node, idx));
        } else {
            node = node?.[seg];
            path.push(seg);
        }
    }
    return path;
}

// After a list changed length at `from`: the unkeyed items from there on moved, and their
// _chainPaths (baked in at construction/patch time, see writeValue) would route RPC calls
// to the wrong list position -- restamp them to their new index. Keyed items keep theirs.
function restamp(list: any[], listPath: string[], from: number): void {
    for (let i = from; i < list.length; i++) {
        const item = list[i];
        if (item != null && typeof item === "object" && "_chainPath" in item) {
            item._chainPath = [...listPath, listSegment(item, i)];
        }
    }
}

function readValue(root: any, pointer: string): any {
    const segments = splitPointer(pointer);
    if (segments.length === 0) return root;
    const { parent, key } = resolveParent(root, segments);
    return parent?.[key];
}

// `insert` distinguishes RFC 6902 "add" (insert at index, shifting later
// elements up) from "replace" (overwrite in place). Getting this wrong for
// arrays silently diverges the client list from the server's model, which
// later surfaces as sparse `undefined` holes when a subsequent "add" writes
// past the (now too-short) array length.
function writeValue(root: any, pointer: string, value: any, insert: boolean): void {
    const segments = splitPointer(pointer);
    const { parent, key } = resolveParent(root, segments);
    if (parent == null) return;
    // The chainPath a freshly-constructed entity at this position would get (chainPathAt),
    // with no need to track which Store instance "owns" whatever position this op writes to.
    const parentPath = chainPathAt(root, segments.slice(0, -1));
    if (Array.isArray(parent)) {
        // Never write past the end: parent[idx] = x beyond length leaves sparse holes that read as undefined.
        const idx = key === "-" ? parent.length : Math.min(Number(key), parent.length);
        const toWrite = wrapEntity(value, root._transport, [...parentPath, listSegment(value, idx)]);
        if (insert) {
            parent.splice(idx, 0, toWrite);
            // Inserting shifted every element after idx up one slot (mirrors removeValue).
            restamp(parent, parentPath, idx + 1);
        } else {
            parent[idx] = toWrite;  // idx === length appends
        }
        return;
    }
    parent[key] = wrapEntity(value, root._transport, [...parentPath, key]);
}

function removeValue(root: any, pointer: string): void {
    const segments = splitPointer(pointer);
    const { parent, key } = resolveParent(root, segments);
    if (parent == null) return;
    if (Array.isArray(parent)) {
        const index = Number(key);
        parent.splice(index, 1);
        // Every entity after the removed index just shifted down one slot.
        restamp(parent, chainPathAt(root, segments.slice(0, -1)), index);
    } else {
        delete parent[key];
    }
}

/** Applies one RFC 6902 JSON Patch op (as streamed by an observable pydantic
 * model's `stream_changes()`, see `common._ObservableMixin`) directly onto a
 * generated `*Store` instance or any of its deep-observable mobx fields. */
export function applyJsonPatch(root: any, op: JsonPatchOp): void {
    switch (op.op) {
        case "add":
            writeValue(root, op.path, op.value, true);
            return;
        case "replace":
            writeValue(root, op.path, op.value, false);
            return;
        case "remove":
            removeValue(root, op.path);
            return;
        case "move": {
            if (!op.from_path) return;
            const value = readValue(root, op.from_path);
            if (value === undefined) return;  // nothing at the source: do not insert an undefined item
            removeValue(root, op.from_path);
            writeValue(root, op.path, value, true);
            return;
        }
        case "copy": {
            if (!op.from_path) return;
            const value = readValue(root, op.from_path);
            if (value === undefined) return;
            writeValue(root, op.path, value, true);
            return;
        }
        case "test":
            return;
    }
}
