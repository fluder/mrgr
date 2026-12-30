import { imageMimeType } from "./store";

/** What an <img> gets for a picture that is not there: the broken sign, without a request. */
const BROKEN = "data:,";

/** Turns the address of a picture written in a file into something an <img> can load. */
export type ImageResolver = (src: string) => Promise<string>;

/** A web or inline address: the browser loads it as it is. */
export function isExternalImage(src: string): boolean {
    return /^([a-z][a-z0-9+.-]*:|\/\/)/i.test(src);
}

/** Project path of a picture written in `fromFile` (a leading "/" is the project root); null: it leads out of the project. */
export function projectImagePath(fromFile: string, src: string): string | null {
    let path = src.split(/[?#]/)[0];
    try { path = decodeURIComponent(path); } catch { /* a lone "%": taken as written */ }
    const parts = path.startsWith("/") ? [] : fromFile.split("/").slice(0, -1);
    for (const part of path.split("/")) {
        if (part === "..") {
            if (!parts.length) return null;
            parts.pop();
        } else if (part && part !== ".") {
            parts.push(part);
        }
    }
    return parts.join("/");
}

/**
 * Resolver for the pictures of `fromFile`. `loader` reads a project file's bytes as base64 (null: nothing
 * to read with). Pictures become data: URLs, in which an svg runs no script.
 */
export function imageResolver(fromFile: string, loader: (path: string) => (() => Promise<string>) | null): ImageResolver {
    const cache = new Map<string, Promise<string>>();
    return (src) => {
        if (isExternalImage(src)) return Promise.resolve(src);
        const path = projectImagePath(fromFile, src);
        const mime = imageMimeType(path);
        if (!path || !mime) return Promise.resolve(BROKEN);
        let url = cache.get(path);
        if (!url) {
            const read = loader(path);
            if (!read) return Promise.resolve(BROKEN);
            url = read().then(data => `data:${mime};base64,${data}`, () => BROKEN);
            cache.set(path, url);
        }
        return url;
    };
}
