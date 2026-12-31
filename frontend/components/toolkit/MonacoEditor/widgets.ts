/** Monaco's own widgets over the text. They handle their touches themselves. */
export const EDITOR_WIDGETS = '.find-widget, .suggest-widget, .suggest-details-container, .monaco-hover, .zone-widget, .parameter-hints-widget, .rename-box';

export const isOnEditorWidget = (target: EventTarget | null) => target instanceof Element && !!target.closest(EDITOR_WIDGETS);
