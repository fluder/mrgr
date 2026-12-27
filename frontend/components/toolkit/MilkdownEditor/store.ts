import { Editor, rootCtx, defaultValueCtx, editorViewCtx, editorViewOptionsCtx, remarkStringifyOptionsCtx } from "@milkdown/kit/core";
import { commonmark, toggleStrongCommand, toggleEmphasisCommand, wrapInHeadingCommand, wrapInBulletListCommand, wrapInOrderedListCommand, createCodeBlockCommand, toggleLinkCommand, insertImageCommand, imageSchema, htmlSchema, remarkPreserveEmptyLinePlugin } from "@milkdown/kit/preset/commonmark";
import { gfm, insertTableCommand } from "@milkdown/kit/preset/gfm";
import { history as historyPlugin } from "@milkdown/kit/plugin/history";
import { listener, listenerCtx } from "@milkdown/kit/plugin/listener";
import { callCommand, getMarkdown, $view } from "@milkdown/kit/utils";
import { Selection } from "@milkdown/kit/prose/state";
import type { Node } from "@milkdown/kit/prose/model";
import { initComponentStore, noop } from "@/utils/mobx";
import { isBrTag } from "@/utils/markdown";

export type ToolbarAction = "heading" | "bold" | "italic" | "bullet" | "ordered" | "code" | "link" | "table";

// Serialization options chosen so that an untouched document round-trips with as few
// textual differences as possible (dash bullets, dash rules, compact tables).
const STRINGIFY_OPTIONS = { bullet: "-" as const, rule: "-" as const, tablePipeAlign: false, tableCellPadding: false };

// Without Milkdown's "preserve empty line" plugin: with it every empty paragraph (and empty table cell)
// is written to the Markdown as a `<br />` tag. Without it an empty line is only a paragraph break.
const EMPTY_LINE_AS_TAG: unknown[] = [remarkPreserveEmptyLinePlugin.plugin, remarkPreserveEmptyLinePlugin.options];
const COMMONMARK = commonmark.filter(p => !EMPTY_LINE_AS_TAG.includes(p));

// A list item may not start with a blank line in Markdown: what follows would fall out of the item.
// So an empty paragraph in an item is written with nothing between it and the next block.
type JoinNode = { type: string; children?: unknown[] };
const joinInListItem = (left: JoinNode, _right: JoinNode, parent: JoinNode) =>
    parent.type === "listItem" && left.type === "paragraph" && !left.children?.length ? -1 : undefined;

export class MilkdownEditorStore {
    value: string = "";
    fontSize: number = 14;
    onChange: (markdown: string) => void = noop;
    isTouch: boolean = false;
    // Compact: grows with its text (up to a limit) instead of filling its parent; for short inputs.
    compact: boolean = false;
    // Image files pasted or dropped into the editor.
    onFiles: (files: File[]) => void = noop;
    // Turns the src of an image into something an <img> can show (e.g. a thumbnail data URL); null = use src as is.
    resolveImage: ((src: string) => Promise<string | null>) | null = null;

    vkbVisible: boolean = false;
    vkbCollapsed: boolean = true;
    linkDialogOpen: boolean = false;
    linkHref: string = "https://";
    ready: boolean = false;
    _vkbHistoryPushed: boolean = false;
    _editor: Editor | null = null;
    _disposed: boolean = false;

    constructor() {
        initComponentStore(this, {
            _vkbHistoryPushed: false,
            _editor: false,
            _disposed: false,
        });
    }

    async attach(root: HTMLElement) {
        this._disposed = false;
        const editor = await Editor.make()
            .config(ctx => {
                ctx.set(rootCtx, root);
                ctx.set(defaultValueCtx, this.value);
                ctx.update(remarkStringifyOptionsCtx, o => ({ ...o, ...STRINGIFY_OPTIONS, join: [...(o.join ?? []), joinInListItem] }));
                ctx.update(editorViewOptionsCtx, o => ({
                    ...o,
                    attributes: {
                        class: "md_preview milkdown_editor__doc",
                        spellcheck: "false",
                        ...(this.isTouch ? { inputmode: "none" } : {}),
                    },
                }));
                ctx.get(listenerCtx).markdownUpdated((_ctx, markdown, prev) => {
                    if (markdown !== prev) this.onChange(markdown);
                });
            })
            .use(COMMONMARK)
            .use(gfm)
            .use(this._imageView())
            .use(this._htmlView())
            .use(historyPlugin)
            .use(listener)
            .create();
        if (this._disposed) {
            editor.destroy();
            return;
        }
        this._editor = editor;
        this.ready = true;
    }

    // Images are shown through `resolveImage`, so sources the browser cannot load (custom schemes) still render.
    _imageView() {
        return $view(imageSchema.node, () => (node) => {
            const dom = document.createElement("img");
            dom.className = "milkdown_editor__image";
            let shown = "";
            const apply = (src: string, alt: string) => {
                dom.alt = alt || "";
                if (src === shown) return;
                shown = src;
                dom.removeAttribute("src");
                const resolve = this.resolveImage;
                if (!resolve) { dom.src = src; return; }
                resolve(src).then(url => { if (shown === src && url) dom.src = url; }).catch(() => {});
            };
            apply(node.attrs.src, node.attrs.alt);
            return {
                dom,
                update: (next) => {
                    if (next.type !== node.type) return false;
                    apply(next.attrs.src, next.attrs.alt);
                    return true;
                },
            };
        });
    }

    // HTML in the text is shown as its source. A `<br>` (saved by older versions for empty lines) shows as
    // nothing, so its line looks empty; the text keeps it as written.
    _htmlView() {
        return $view(htmlSchema.node, () => (node) => {
            const dom = document.createElement("span");
            dom.dataset.type = "html";
            dom.dataset.value = node.attrs.value;
            if (!isBrTag(node.attrs.value)) dom.textContent = node.attrs.value;
            return { dom };
        });
    }

    insertImage(src: string, alt: string) {
        this._editor?.action(callCommand(insertImageCommand.key, { src, alt }));
    }

    // The text as it is now (`onChange` lags behind typing) and its document; null while there is no editor.
    snapshot(): { markdown: string; doc: Node } | null {
        return this._editor?.action(ctx => ({ markdown: getMarkdown()(ctx), doc: ctx.get(editorViewCtx).state.doc })) ?? null;
    }

    // Takes `sent` (an earlier snapshot's document) off the start of the text, in place, so typing goes on.
    // A text changed inside that part is left whole.
    removeStart(sent: Node) {
        this._editor?.action(ctx => {
            const view = ctx.get(editorViewCtx);
            const to = sent.content.findDiffStart(view.state.doc.content) ?? view.state.doc.content.size;
            if (to >= Selection.atEnd(sent).from) view.dispatch(view.state.tr.delete(0, to));
        });
    }

    focus() {
        this._editor?.action(ctx => ctx.get(editorViewCtx).focus());
    }

    dispose() {
        this._disposed = true;
        this.ready = false;
        this._editor?.destroy();
        this._editor = null;
        if (this.vkbVisible) this.closeVkb();
    }

    run(action: ToolbarAction) {
        const ed = this._editor;
        if (!ed) return;
        if (action === "link") {
            this.linkDialogOpen = true;
            return;
        }
        ed.action(ctx => {
            const view = ctx.get(editorViewCtx);
            if (!this.isTouch) view.focus();
        });
        switch (action) {
            case "heading": ed.action(callCommand(wrapInHeadingCommand.key, 2)); break;
            case "bold": ed.action(callCommand(toggleStrongCommand.key)); break;
            case "italic": ed.action(callCommand(toggleEmphasisCommand.key)); break;
            case "bullet": ed.action(callCommand(wrapInBulletListCommand.key)); break;
            case "ordered": ed.action(callCommand(wrapInOrderedListCommand.key)); break;
            case "code": ed.action(callCommand(createCodeBlockCommand.key)); break;
            case "table": ed.action(callCommand(insertTableCommand.key, { row: 3, col: 3 })); break;
        }
    }

    setLinkHref(v: string) { this.linkHref = v; }

    confirmLink() {
        const href = this.linkHref.trim();
        this.linkDialogOpen = false;
        this.linkHref = "https://";
        if (!href) return;
        this._editor?.action(callCommand(toggleLinkCommand.key, { href }));
    }

    cancelLink() {
        this.linkDialogOpen = false;
        this.linkHref = "https://";
    }

    // Keys from the on-screen keyboard go through ProseMirror: text input rules and key
    // bindings (Enter in lists, Backspace joining blocks) run as for a physical keyboard.
    handleVkbKey(key: string) {
        this._editor?.action(ctx => {
            const view = ctx.get(editorViewCtx);
            if (key === "Enter" || key === "Backspace") {
                const ev = new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true });
                if (view.someProp("handleKeyDown", f => f(view, ev))) return;
                if (key === "Backspace") {
                    const { from, to, empty } = view.state.selection;
                    if (!empty) view.dispatch(view.state.tr.delete(from, to).scrollIntoView());
                    else if (from > 0) view.dispatch(view.state.tr.delete(from - 1, from).scrollIntoView());
                } else {
                    view.dispatch(view.state.tr.split(view.state.selection.from).scrollIntoView());
                }
                return;
            }
            const { from, to } = view.state.selection;
            if (view.someProp("handleTextInput", f => f(view, from, to, key, () => view.state.tr.insertText(key, from, to)))) return;
            view.dispatch(view.state.tr.insertText(key, from, to).scrollIntoView());
        });
    }

    handlePopState() {
        if (!this.vkbVisible) return;
        if (!this.vkbCollapsed) {
            this.vkbCollapsed = true;
            window.history.pushState({ vkb: true }, "");
            this._vkbHistoryPushed = true;
            return;
        }
        this._vkbHistoryPushed = false;
        this.vkbVisible = false;
        this.vkbCollapsed = true;
    }

    applyVkbVisible(visible: boolean) { this.vkbVisible = visible; }
    applyVkbCollapsed(collapsed: boolean) { this.vkbCollapsed = collapsed; }

    openVkb() {
        if (!this.vkbVisible) {
            window.history.pushState({ vkb: true }, "");
            this._vkbHistoryPushed = true;
        }
        this.vkbVisible = true;
    }

    closeVkb() {
        if (this._vkbHistoryPushed) {
            this._vkbHistoryPushed = false;
            window.history.replaceState({ pwa_guard: true }, "");
        }
        this.vkbVisible = false;
        this.vkbCollapsed = true;
    }
}
