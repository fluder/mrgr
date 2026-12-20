"""Files in a browser session (testing uploads).

Downloads go into one folder the browser can read and mrgr-agent can list: `<jail dir>/downloads`
for jailed browsers (the jail's directory is shared at the same path), `/tmp/chrome-<id>-downloads`
otherwise. Upload and drop take files only from that folder, by name, so a browser never gets a
path from outside its own jail.
"""
from __future__ import annotations

import asyncio
import json
import os

from agent.log import browser as logger
from common.tracing import traced

_PARTIAL = ".crdownload"  # Chromium's name for a download in progress


class BrowserFiles:
    def __init__(self, cdp_session, downloads_dir: str) -> None:
        self._cdp = cdp_session
        self.downloads_dir = downloads_dir
        os.makedirs(downloads_dir, mode=0o700, exist_ok=True)
        self._download_lock = asyncio.Lock()
        self._forcing = False                    # a `download` waits for its document response
        self._names: dict[str, str] = {}         # download guid -> suggested file name
        self._done: dict[str, asyncio.Future] = {}  # download guid -> final state
        self._began: asyncio.Future | None = None

    def start(self) -> None:
        self._cdp.subscribe(self._on_event)

    async def set_download_folder(self) -> None:
        """Downloads land in the folder without a dialog (per connection: a replaced tab too)."""
        params = {"behavior": "allow", "downloadPath": self.downloads_dir}
        try:
            await self._cdp.send_cmd("Browser.setDownloadBehavior", {**params, "eventsEnabled": True})
        except Exception:
            try:  # older Chromium: the page-level (deprecated) variant
                await self._cdp.send_cmd("Page.setDownloadBehavior", params)
            except Exception as e:
                logger.warning("browser: setting the download folder failed: %s", e)

    def downloads(self) -> list[dict]:
        """[{name, size, complete}], newest first."""
        out = []
        try:
            entries = list(os.scandir(self.downloads_dir))
        except OSError:
            return []
        for e in entries:
            if not e.is_file(follow_symlinks=False):
                continue
            st = e.stat(follow_symlinks=False)
            partial = e.name.endswith(_PARTIAL)
            out.append({"name": e.name[:-len(_PARTIAL)] if partial else e.name, "size": st.st_size,
                        "complete": not partial, "_mtime": st.st_mtime})
        out.sort(key=lambda d: d["_mtime"], reverse=True)
        return [{k: v for k, v in d.items() if k != "_mtime"} for d in out]

    def paths(self, names: list[str]) -> list[str]:
        """Paths of finished downloads by name; refused for anything else."""
        if not names:
            raise ValueError("no file names given")
        paths = []
        for name in names:
            if not name or os.path.basename(name) != name or name in (".", ".."):
                raise ValueError(f"{name!r}: give a file name from `mrgr browser downloads`")
            path = os.path.join(self.downloads_dir, name)
            if os.path.islink(path) or not os.path.isfile(path):
                if os.path.isfile(path + _PARTIAL):
                    raise ValueError(f"{name}: still downloading")
                raise ValueError(f"{name}: no such download (see `mrgr browser downloads`)")
            paths.append(path)
        return paths

    async def upload(self, selector: str, names: list[str]) -> list[str]:
        """Set downloaded files on an <input type=file> (hidden ones too), as if picked in its
        dialog: the page gets its change event. Returns the file names."""
        paths = self.paths(names)
        object_id = await self._element(selector)
        try:
            kind = await self._cdp.send_cmd("Runtime.callFunctionOn", {
                "objectId": object_id, "returnByValue": True,
                "functionDeclaration": "function() { return this.tagName === 'INPUT' && this.type === 'file'"
                                       " ? (this.multiple ? 'multiple' : 'single') : '' }"})
            kind = (kind.get("result") or {}).get("value") or ""
            if not kind:
                raise ValueError(f"{selector!r} is not an <input type=file>")
            if kind == "single" and len(paths) > 1:
                raise ValueError(f"{selector!r} takes one file only")
            await self._cdp.send_cmd("DOM.setFileInputFiles", {"files": paths, "objectId": object_id})
        finally:
            try:
                await self._cdp.send_cmd("Runtime.releaseObject", {"objectId": object_id})
            except Exception:
                pass
        return [os.path.basename(p) for p in paths]

    async def drop(self, selector: str, names: list[str]) -> list[str]:
        """Drag downloaded files onto an element (scrolled into view) and drop them there:
        dragenter, dragover, drop with the files, like a drop from the desktop."""
        paths = self.paths(names)
        r = await self._cdp.send_cmd("Runtime.evaluate", {"returnByValue": True, "expression": (
            "(() => { const e = document.querySelector(%s); if (!e) return null;"
            " e.scrollIntoView({block: 'center', inline: 'center'}); const r = e.getBoundingClientRect();"
            " return {x: r.left + r.width / 2, y: r.top + r.height / 2}; })()") % json.dumps(selector)})
        point = (r.get("result") or {}).get("value")
        if r.get("exceptionDetails") or not point:
            raise ValueError(f"no element matches {selector!r}")
        data = {"items": [], "files": paths, "dragOperationsMask": 1}  # 1 = copy
        for kind in ("dragEnter", "dragOver", "drop"):
            await self._cdp.send_cmd("Input.dispatchDragEvent",
                                     {"type": kind, "x": point["x"], "y": point["y"], "data": data})
        return [os.path.basename(p) for p in paths]

    @traced(args=False)  # the URL may carry a signed query / credentials
    async def download(self, url: str) -> dict:
        """Make the browser download `url` even if it would show it (an image, a PDF): its
        document responses get `Content-Disposition: attachment` while this call waits (CDP
        Fetch, documents only), then normal handling is restored. Returns {name, size}."""
        if not url.startswith(("http://", "https://")):
            raise ValueError("give an http(s) URL")
        async with self._download_lock:
            loop = asyncio.get_running_loop()
            self._began = loop.create_future()
            self._forcing = True
            try:
                # The download behavior is browser-wide: another CDP client (`mrgr browser cdp`,
                # e.g. Playwright) may have replaced it, so set the folder again.
                await self.set_download_folder()
                await self._cdp.send_cmd("Fetch.enable", {"patterns": [
                    {"urlPattern": "*", "resourceType": "Document", "requestStage": "Response"}]})
                await self._cdp.send_cmd("Page.navigate", {"url": url})
                guid = await asyncio.wait_for(asyncio.shield(self._began), 30)
            except asyncio.TimeoutError:
                raise RuntimeError("the download didn't start in 30 s (does the URL answer?)") from None
            finally:
                self._forcing = False
                try:
                    await self._cdp.send_cmd("Fetch.disable")
                except Exception as e:
                    logger.warning("browser: Fetch.disable failed: %s", e)
            try:
                state = await asyncio.wait_for(asyncio.shield(self._done[guid]), self._DOWNLOAD_TIMEOUT)
            except asyncio.TimeoutError:
                raise RuntimeError(f"the download didn't finish in {self._DOWNLOAD_TIMEOUT:.0f} s") from None
            name = self._names.pop(guid, "")
            self._done.pop(guid, None)
            if state != "completed":
                raise RuntimeError("the download was cancelled")
            size = next((d["size"] for d in self.downloads() if d["name"] == name and d["complete"]), None)
            return {"name": name, "size": size}

    async def _on_event(self, method: str, params: dict) -> None:
        if method == "__connected__":
            await self.set_download_folder()
        elif method == "Fetch.requestPaused":
            await self._on_paused(params)
        elif method in ("Browser.downloadWillBegin", "Page.downloadWillBegin"):
            guid = params.get("guid") or ""
            self._names[guid] = params.get("suggestedFilename") or ""
            self._done.setdefault(guid, asyncio.get_running_loop().create_future())
            if self._began is not None and not self._began.done():
                self._began.set_result(guid)
        elif method in ("Browser.downloadProgress", "Page.downloadProgress"):
            state = params.get("state")
            fut = self._done.get(params.get("guid") or "")
            if state in ("completed", "canceled") and fut is not None and not fut.done():
                fut.set_result(state)

    # -- download a URL --------------------------------------------------------------------

    _DOWNLOAD_TIMEOUT = 120.0

    async def _on_paused(self, params: dict) -> None:
        request_id = params.get("requestId")
        status = int(params.get("responseStatusCode") or 0)
        try:
            if self._forcing and 200 <= status < 300:
                headers = [h for h in (params.get("responseHeaders") or [])
                           if (h.get("name") or "").lower() != "content-disposition"]
                headers.append({"name": "Content-Disposition", "value": "attachment"})
                # Chromium refuses headers without the status code ("both should be provided")
                await self._cdp.send_cmd("Fetch.continueResponse", {
                    "requestId": request_id, "responseCode": status, "responseHeaders": headers})
                return
        except Exception as e:
            logger.warning("browser: forcing a download failed: %s", e)
        try:  # redirects, errors, anything after the call, a failed override: untouched
            await self._cdp.send_cmd("Fetch.continueRequest", {"requestId": request_id})
        except Exception as e:
            logger.debug("browser: continuing paused request failed: %s", e)

    # -- upload / drop ---------------------------------------------------------------------

    async def _element(self, selector: str) -> str:
        r = await self._cdp.send_cmd("Runtime.evaluate", {
            "expression": f"document.querySelector({json.dumps(selector)})", "returnByValue": False})
        if r.get("exceptionDetails"):
            raise ValueError(f"bad selector {selector!r}")
        object_id = (r.get("result") or {}).get("objectId")
        if not object_id:
            raise ValueError(f"no element matches {selector!r}")
        return object_id
