# Forked Monaco editor core

Optional replacement for the editor core of the prebuilt `monaco-editor` package, so that Monaco
internals can be patched. **Off by default**: without the build flag the image serves the npm
package (`node_modules/monaco-editor/min/vs`) exactly as before.

## What is here

| path | content |
|---|---|
| `src/vs/{base,platform,editor}` | the TypeScript sources the editor core is built from: VS Code `src/vs` at commit `86f5a62f058e3905f74a9fa65d04b2f3b533408e` (the commit `monaco-editor` 0.55.1 declares as `vscodeCommitId`), reduced to the files the bundle reaches (1048 files, ~11 MB; no tests, no node/electron code) |
| `src/vs/nls.js`, `src/vs/nls.messages.js` | the two small files of `src/vs` root the core needs, taken from the `esm/vs` folder of the npm package `monaco-editor@0.55.1` |
| `entry.ts` | entry of the bundle: `editor.main.ts` (all contributions + standalone features) and the public API exports, the same content as the `editor.api-<hash>` chunk of the prebuilt AMD build |
| `build.mjs` | bundles `entry.ts` with esbuild and replaces that chunk in a copy of `min/vs` |
| `LICENSE` | MIT license of the sources (Microsoft) |
| `ThirdPartyNotices.txt` | licenses of third-party code inside the VS Code sources (Node.js `path`, marked, DOMPurify, xterm.js) |

Everything else of the editor (loader, `editor.main`, basic languages, css/html/json/typescript
services, workers, css, nls) is the prebuilt npm package, unchanged. CSS is not bundled: the fork
uses `editor/editor.main.css` of the package (if a patch needs a CSS change, add the `.css` file under
`src/vs` and extend `build.mjs`).

## How it is built

`node build.mjs <node_modules/monaco-editor/min/vs> <served vs dir>` (esbuild 0.25.0, one second).
The script reads the prebuilt chunk, takes its AMD id (`vs/editor.api-<hash>`) and checks that it
exports the expected names; it then writes the bundle under the same file name and id, so the other
chunks import it without changes. Any mismatch (missing chunk, other export list, esbuild warning)
stops the build with exit code 1.

* Image build: `ARG MONACO_FORK=0` in `Dockerfile.prod` / `Dockerfile.release`; with `1` the
  `RUN` after the Monaco copy installs esbuild here and runs the script on `/srv/vs`. The stack passes
  the build arg from the stack variable `monaco_fork` (set per env in the vault: `monaco_fork: {<env>: true}`).
* Dev container (`main_dev.sh`): runtime env `MONACO_FORK=1`.
* `monaco-editor` is pinned to exactly `0.55.1` in `package.json`: the chunk id and exports of the
  prebuilt tree must match this fork.

## Patching

Edit the TypeScript under `src/vs`, keep each change small and mark it with a comment starting with
`// FORK:` so that it can be found and re-applied (`grep -rn "FORK:" src`).

## License and changes (notice)

`src/vs` is a **modified copy** of the `src/vs` folder of Visual Studio Code
(https://github.com/microsoft/vscode) at commit `86f5a62f` (`86f5a62f058e3905f74a9fa65d04b2f3b533408e`),
plus `src/vs/nls.js` and `src/vs/nls.messages.js` from the npm package `monaco-editor@0.55.1`.

* License: MIT License, Copyright (c) Microsoft Corporation; full text in [`LICENSE`](LICENSE).
* Third-party code that VS Code itself vendors inside these sources (Node.js `path`, marked, DOMPurify,
  a part of xterm.js) keeps its own license: see [`ThirdPartyNotices.txt`](ThirdPartyNotices.txt).

Our changes to the VS Code sources (each marked with a `// FORK:` comment, see `grep -rn "FORK:" src`):

* `src/vs/base/common/async.ts`: new `TimeoutTimer.cancelAndSetLazy` and `RunOnceScheduler.scheduleLazy`: same
  timing as `cancelAndSet` / `schedule`, but a pending timer that fires no later than the new due time is kept
  and re-arms itself, instead of clearTimeout + setTimeout on every call.
* `src/vs/base/browser/ui/scrollbar/scrollableElement.ts`: the scrollbar hide timeout is re-armed lazily
  (`cancelAndSetLazy`, called on every scroll).
* `src/vs/editor/common/model/tokens/abstractSyntaxTokenBackend.ts`,
  `src/vs/editor/browser/viewParts/viewLines/viewLines.ts`,
  `src/vs/editor/contrib/semanticTokens/browser/viewportSemanticTokens.ts`: their per-scroll-frame schedulers
  use `scheduleLazy`.
* `src/vs/editor/browser/viewParts/overlayWidgets/overlayWidgets.ts`: widget node sizes are cached and kept up to
  date by a `ResizeObserver`, and the editor's page position is read only when a fixed overflow widget needs it,
  so a render does not force a layout every frame.
* `src/vs/editor/browser/viewParts/indentGuides/indentGuides.ts`: the line start is read from the DOM only for
  lines with an indent guide and only when a wrapping indent can move it; otherwise it is 0.
* `src/vs/editor/contrib/stickyScroll/browser/stickyScrollProvider.ts`: sticky-scroll candidates are computed for a
  window around the visible range and reused while the visible range stays inside it; children start lines and
  hidden-area identity are cached.
* `src/vs/editor/contrib/stickyScroll/browser/stickyScrollController.ts`: while the editor scrolls, the sticky
  lines are recomputed at most every 250 ms (`STICKY_SCROLL_UPDATE_INTERVAL_MS`), plus one trailing recompute.

Files of VS Code that the bundle does not reach were removed (see "What is here").

## Updating to a new Monaco version

1. Check the `vscodeCommitId` in the `package.json` of the new `monaco-editor` release.
2. Get `src/vs/{base,platform,editor}` at that commit; replace the folder content, then re-apply the
   `FORK:` changes (diff against the old tree).
3. Refresh `src/vs/nls.js` and `src/vs/nls.messages.js` from `esm/vs` of the new package; compare the
   `monaco-editor` repo's `src/editor/*.ts` and `build/amd` with `entry.ts` and `build.mjs`
   (expected export list in `build.mjs`).
4. Prune files the bundle no longer reaches / add new ones (esbuild reports missing files), pin the
   new version in `frontend/package.json` and rebuild with the flag on.
