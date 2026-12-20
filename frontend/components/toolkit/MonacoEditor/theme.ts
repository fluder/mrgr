import * as monaco from 'monaco-editor';
import { autorun } from 'mobx';
import { appStore } from '@/app_store';


const MONACO_THEME_MAP: Record<string, string> = {
    darcula: 'mrgr-darcula',
    dark:    'vs-dark',
    monokai: 'mrgr-monokai',
    dracula: 'mrgr-dracula',
    phosphor: 'mrgr-phosphor',
    light:   'vs',
};

export function getMonacoTheme(appTheme: string): string {
    return MONACO_THEME_MAP[appTheme] ?? 'vs-dark';
}

export function registerThemes() {
    monaco.editor.defineTheme('mrgr-darcula', {
        base: 'vs-dark',
        inherit: true,
        rules: [
            { token: 'comment',            foreground: '808080', fontStyle: 'italic' },
            { token: 'keyword',            foreground: 'cc7832', fontStyle: 'bold' },
            { token: 'string',             foreground: '6a8759' },
            { token: 'number',             foreground: '6897bb' },
            { token: 'type',               foreground: 'cc7832' },
            { token: 'class',              foreground: 'cc7832' },
            { token: 'function',           foreground: 'ffc66d' },
            { token: 'variable',           foreground: '9876aa' },
            { token: 'variable.predefined',foreground: '9876aa' },
            { token: 'constant',           foreground: '9876aa' },
            { token: 'identifier',         foreground: 'a9b7c6' },
            { token: 'delimiter',          foreground: 'a9b7c6' },
            { token: 'tag',                foreground: 'e8bf6a' },
            { token: 'attribute.name',     foreground: 'bababa' },
            { token: 'attribute.value',    foreground: '6a8759' },
        ],
        colors: {
            'editor.background':                  '#232425',
            'editor.foreground':                  '#a9b7c6',
            'editor.lineHighlightBackground':     '#ffffff0A',
            'editor.selectionBackground':         '#264f78',
            'editor.inactiveSelectionBackground': '#323335',
            'editorCursor.foreground':            '#f7f7f7',
            'editorLineNumber.foreground':        '#606366',
            'editorLineNumber.activeForeground':  '#a4a3a3',
            'editorIndentGuide.background1':      '#3d3d3d',
            'editorIndentGuide.activeBackground1':'#606060',
            'editorWidget.background':            '#2f3032',
            'editorSuggestWidget.background':     '#2f3032',
            'editorSuggestWidget.border':         '#454749',
            'editorSuggestWidget.selectedBackground': '#2d384c',
            'input.background':                   '#2f3032',
            'input.border':                       '#414245',
            'scrollbarSlider.background':         '#434445',
            'scrollbarSlider.hoverBackground':    '#474849',
            'scrollbarSlider.activeBackground':   '#474849',
        }
    });

    monaco.editor.defineTheme('mrgr-monokai', {
        base: 'vs-dark',
        inherit: true,
        rules: [
            { token: 'comment',        foreground: '75715e', fontStyle: 'italic' },
            { token: 'keyword',        foreground: 'f92672' },
            { token: 'string',         foreground: 'e6db74' },
            { token: 'number',         foreground: 'ae81ff' },
            { token: 'type',           foreground: '66d9e8' },
            { token: 'class',          foreground: 'a6e22e' },
            { token: 'function',       foreground: 'a6e22e' },
            { token: 'variable',       foreground: 'f8f8f2' },
            { token: 'constant',       foreground: 'ae81ff' },
            { token: 'tag',            foreground: 'f92672' },
            { token: 'attribute.name', foreground: 'a6e22e' },
            { token: 'attribute.value',foreground: 'e6db74' },
        ],
        colors: {
            'editor.background':                  '#272822',
            'editor.foreground':                  '#f8f8f2',
            'editor.lineHighlightBackground':     '#3e3d32',
            'editor.selectionBackground':         '#49483e',
            'editor.inactiveSelectionBackground': '#49483e88',
            'editorCursor.foreground':            '#f8f8f0',
            'editorLineNumber.foreground':        '#90908a',
            'editorLineNumber.activeForeground':  '#c2c2bf',
            'editorWidget.background':            '#1e1f1c',
            'editorWidget.border':                '#75715e',
            'scrollbarSlider.background':         '#49483eaa',
            'scrollbarSlider.hoverBackground':    '#75715eaa',
            'scrollbarSlider.activeBackground':   '#908b7eaa',
        }
    });

    monaco.editor.defineTheme('mrgr-dracula', {
        base: 'vs-dark',
        inherit: true,
        rules: [
            { token: 'comment',        foreground: '6272a4', fontStyle: 'italic' },
            { token: 'keyword',        foreground: 'ff79c6' },
            { token: 'string',         foreground: 'f1fa8c' },
            { token: 'number',         foreground: 'bd93f9' },
            { token: 'type',           foreground: '8be9fd', fontStyle: 'italic' },
            { token: 'class',          foreground: '50fa7b' },
            { token: 'function',       foreground: '50fa7b' },
            { token: 'variable',       foreground: 'f8f8f2' },
            { token: 'constant',       foreground: 'bd93f9' },
            { token: 'tag',            foreground: 'ff79c6' },
            { token: 'attribute.name', foreground: '50fa7b' },
            { token: 'attribute.value',foreground: 'f1fa8c' },
        ],
        colors: {
            'editor.background':                  '#282a36',
            'editor.foreground':                  '#f8f8f2',
            'editor.lineHighlightBackground':     '#44475a',
            'editor.selectionBackground':         '#44475a',
            'editor.inactiveSelectionBackground': '#44475a88',
            'editorCursor.foreground':            '#f8f8f2',
            'editorLineNumber.foreground':        '#6272a4',
            'editorLineNumber.activeForeground':  '#f8f8f2',
            'editorWidget.background':            '#21222c',
            'editorWidget.border':                '#6272a4',
            'editorSuggestWidget.selectedBackground': '#44475a',
            'scrollbarSlider.background':         '#44475aaa',
            'scrollbarSlider.hoverBackground':    '#6272a4aa',
            'scrollbarSlider.activeBackground':   '#bd93f9aa',
        }
    });
    monaco.editor.defineTheme('mrgr-phosphor', {
        base: 'vs-dark',
        inherit: true,
        rules: [
            { token: 'comment',        foreground: '6e7681', fontStyle: 'italic' },
            { token: 'keyword',        foreground: '40b950' },
            { token: 'string',         foreground: 'a5d6ff' },
            { token: 'number',         foreground: 'e2c081' },
            { token: 'type',           foreground: '7ee787' },
            { token: 'class',          foreground: '7ee787' },
            { token: 'function',       foreground: 'd2a8ff' },
            { token: 'variable',       foreground: 'e6edf3' },
            { token: 'constant',       foreground: 'e2c081' },
            { token: 'tag',            foreground: '40b950' },
            { token: 'attribute.name', foreground: '7ee787' },
            { token: 'attribute.value',foreground: 'a5d6ff' },
        ],
        colors: {
            'editor.background':                  '#0d1017',
            'editor.foreground':                  '#e6edf3',
            'editor.lineHighlightBackground':     '#ffffff0A',
            'editor.selectionBackground':         '#1f3a2a',
            'editor.inactiveSelectionBackground': '#1d222c',
            'editorCursor.foreground':            '#40b950',
            'editorLineNumber.foreground':        '#4a5260',
            'editorLineNumber.activeForeground':  '#8f98a5',
            'editorIndentGuide.background1':      '#1d222c',
            'editorIndentGuide.activeBackground1':'#2f3642',
            'editorWidget.background':            '#151922',
            'editorSuggestWidget.background':     '#151922',
            'editorSuggestWidget.border':         '#262c36',
            'editorSuggestWidget.selectedBackground': '#1f3a2a',
            'input.background':                   '#1d222c',
            'input.border':                       '#2f3642',
            'scrollbarSlider.background':         '#2f364299',
            'scrollbarSlider.hoverBackground':    '#3a4250aa',
            'scrollbarSlider.activeBackground':   '#40b95099',
        }
    });
}

export function setupMonacoThemeSync() {
    registerThemes();
    autorun(() => {
        const settings = appStore.settings;
        const appTheme = settings.effectiveBaseTheme;
        monaco.editor.setTheme(getMonacoTheme(appTheme));
    });
}
