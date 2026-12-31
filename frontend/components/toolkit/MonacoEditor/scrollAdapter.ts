import * as monaco from 'monaco-editor';
import type { FollowAdapter } from '@/components/toolkit/FollowScroller';

const SCROLLABLE = '.monaco-scrollable-element';

function hasOverflow(scrollable: Element): boolean {
    const content = scrollable.firstElementChild as HTMLElement | null;
    if (!content) return false;
    return Math.max(content.scrollHeight, content.offsetHeight) > scrollable.clientHeight + 1
        || Math.max(content.scrollWidth, content.offsetWidth) > scrollable.clientWidth + 1;
}

/** `editor` is the one that scrolls. `followers` are editors beside it that Monaco keeps in step with it (the
 *  left side of a diff). */
export function monacoScrollAdapter(editor: monaco.editor.ICodeEditor, followers: monaco.editor.ICodeEditor[] = []): FollowAdapter {
    return {
        scrollRange: () => {
            const layout = editor.getLayoutInfo();
            return {
                x: Math.max(0, editor.getScrollWidth() - layout.contentWidth),
                y: Math.max(0, editor.getScrollHeight() - layout.height),
            };
        },
        position: () => ({ x: editor.getScrollLeft(), y: editor.getScrollTop() }),
        moveTo: (x, y) => editor.setScrollPosition({ scrollLeft: x, scrollTop: y }, monaco.editor.ScrollType.Immediate),
        onMoved: listener => {
            const sub = editor.onDidScrollChange(e => { if (e.scrollTopChanged || e.scrollLeftChanged) listener(); });
            return () => sub.dispose();
        },
        onResized: listener => {
            const subs = [
                editor.onDidScrollChange(e => { if (e.scrollWidthChanged || e.scrollHeightChanged) listener(); }),
                editor.onDidContentSizeChange(listener),
                editor.onDidLayoutChange(listener),
            ];
            return () => subs.forEach(s => s.dispose());
        },
        // Popups (hover, suggestions, peek) scroll by script. One with nothing to scroll is not counted, so the
        // wheel over it still scrolls the editor.
        scrollsItself: target => {
            const mains = [editor, ...followers].map(e => e.getDomNode()?.querySelector('.editor-scrollable'));
            for (let el = target.closest(SCROLLABLE); el && !mains.includes(el); el = el.parentElement?.closest(SCROLLABLE) ?? null) {
                if (hasOverflow(el)) return true;
            }
            return false;
        },
    };
}
