import asyncio
import json
from typing import Awaitable, Callable

from agent.infra.browser.cdp_session import CDPSession

from agent.log import browser as logger

_BINDING = "__browserFocus"

# Runs in every frame of the page: reports {editable, selection} through the binding when focus
# moves (always) and when the selection changes (only if the state changed; inputs and textareas
# may not fire the document selectionchange, so select/mouseup/keyup re-check). A frame whose focus
# is a child <iframe> stays quiet: the child frame reports for itself.
_FOCUS_JS = (
    "(function(){"
    "if(window.__browserFocusOn)return;window.__browserFocusOn=true;"
    "var B='%s',last='';"
    "var NOTEXT=/^(checkbox|radio|button|submit|reset|file|image|range|color|hidden)$/i;"
    "function deep(){var e=document.activeElement;"
    "while(e&&e.shadowRoot&&e.shadowRoot.activeElement)e=e.shadowRoot.activeElement;return e;}"
    "function editable(e){if(!e)return false;if(e.isContentEditable)return true;"
    "if(e.tagName==='TEXTAREA')return!e.readOnly&&!e.disabled;"
    "if(e.tagName==='INPUT')return!NOTEXT.test(e.type)&&!e.readOnly&&!e.disabled;return false;}"
    "function selected(e){try{if(e&&(e.tagName==='TEXTAREA'||e.tagName==='INPUT')"
    "&&typeof e.selectionStart==='number')return e.selectionStart!==e.selectionEnd;}catch(x){}"
    "var s=window.getSelection();return!!s&&!s.isCollapsed&&s.toString().length>0;}"
    "function report(force){var e=deep();if(e&&(e.tagName==='IFRAME'||e.tagName==='FRAME'))return;"
    "var v=JSON.stringify({editable:editable(e),selection:selected(e)});"
    "if(v===last&&!force)return;last=v;if(window[B])window[B](v);}"
    "function moved(){setTimeout(function(){report(true);},0);}"
    "document.addEventListener('focusin',moved,true);"
    "document.addEventListener('focusout',moved,true);"
    "function changed(){report(false);}"
    "['selectionchange','select','mouseup','keyup'].forEach(function(t){"
    "document.addEventListener(t,changed,true);});"
    "report(true);"
    "})()"
) % _BINDING


class FocusTracker:
    """
    Reports whether the focused element takes text (input, textarea, contenteditable) and whether
    text is selected, from a page script calling a CDP binding (Runtime.bindingCalled) via a shared
    CDPSession. Re-installed on every connect (a replaced tab, a restarted browser).
    """

    def __init__(
        self,
        cdp_session: CDPSession,
        on_change: Callable[[bool, bool], Awaitable[None]],
    ) -> None:
        self._session = cdp_session
        self._on_change = on_change

    def start(self) -> None:
        self._session.subscribe(self._on_event)

    async def stop(self) -> None:
        self._session.unsubscribe(self._on_event)

    async def _on_event(self, method: str, params: dict) -> None:
        try:
            if method == "__connected__":
                await self._install()
            elif method == "__disconnected__":
                await self._on_change(False, False)
            elif method == "Runtime.bindingCalled" and params.get("name") == _BINDING:
                state = json.loads(params.get("payload") or "{}")
                await self._on_change(bool(state.get("editable")), bool(state.get("selection")))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("focus: %s failed: %s", method, exc)

    async def _install(self) -> None:
        await self._session.send_cmd("Runtime.addBinding", {"name": _BINDING})
        await self._session.send_cmd("Page.addScriptToEvaluateOnNewDocument", {"source": _FOCUS_JS})
        await self._session.send_cmd("Runtime.evaluate", {"expression": _FOCUS_JS})  # the current page
