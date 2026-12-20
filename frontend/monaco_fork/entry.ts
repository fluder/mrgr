// Entry of the forked editor core: the same content as the `editor.api-<hash>` chunk of the
// prebuilt monaco-editor/min AMD build (editor.main = all contributions + standalone features,
// exports = the public API). The build wraps the bundle into an AMD module with that chunk's id.
import './src/vs/editor/editor.main.ts';
import * as monaco from './src/vs/editor/editor.api.ts';
export {
	CancellationTokenSource, Emitter, KeyCode, KeyMod, MarkerSeverity, MarkerTag, Position, Range,
	Selection, SelectionDirection, Token, Uri, editor, languages
} from './src/vs/editor/editor.api.ts';
export { monaco };
