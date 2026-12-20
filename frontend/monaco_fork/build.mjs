// Builds the forked editor core and swaps it into a copy of the prebuilt monaco-editor/min/vs tree.
//
//   node build.mjs <min-vs-dir> <out-vs-dir>
//
//   <min-vs-dir>  node_modules/monaco-editor/min/vs of the pinned monaco-editor version
//   <out-vs-dir>  the /vs tree that is served (already a copy of <min-vs-dir>); only the core chunk
//                 editor.api-<hash>.js is replaced in it, everything else (loader, editor.main,
//                 language services, workers, css, nls) stays as shipped.
//
// Every assumption about the prebuilt tree is checked; any mismatch stops the build with exit code 1.
import { build } from 'esbuild';
import { readdirSync, readFileSync, writeFileSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const EXPECTED_EXPORTS = [
	'CancellationTokenSource', 'Emitter', 'KeyCode', 'KeyMod', 'MarkerSeverity', 'MarkerTag', 'Position',
	'Range', 'Selection', 'SelectionDirection', 'Token', 'Uri', 'editor', 'languages', 'monaco'
];

function fail(message) {
	console.error('MONACO FORK BUILD FAILED: ' + message);
	process.exit(1);
}

const [minDir, outDir] = process.argv.slice(2).map((p) => p && resolve(p));
if (!minDir || !outDir) fail('usage: node build.mjs <min-vs-dir> <out-vs-dir>');

// 1. The prebuilt core chunk: its AMD id, dependency list and export names are the contract the
//    other chunks (editor.main, language services) rely on.
const chunks = readdirSync(minDir).filter((f) => /^editor\.api-[\w-]+\.js$/.test(f));
if (chunks.length !== 1) fail(`expected exactly one editor.api-*.js in ${minDir}, found ${chunks.length}`);
const chunkFile = chunks[0];
const original = readFileSync(join(minDir, chunkFile), 'utf8');
const header = original.match(/^define\("(vs\/editor\.api-[\w-]+)",\["exports"\],/);
if (!header) fail(`${chunkFile} does not start with define("vs/editor.api-...",["exports"],`);
const amdId = header[1];
const exportsOfOriginal = [...original.slice(-2000).matchAll(/\b[\w$]+\.(\w+)=/g)].map((m) => m[1]);
for (const name of EXPECTED_EXPORTS) {
	if (!exportsOfOriginal.includes(name)) fail(`${chunkFile} does not export ${name}`);
}
const lastExport = original.lastIndexOf('.monaco=');
if (lastExport < 0) fail(`${chunkFile} has no .monaco= export`);

// 2. Bundle the forked sources (TypeScript as is; vscode needs legacy decorators and no define semantics
//    for class fields; css/font/image imports are served from the prebuilt tree, not bundled).
const result = await build({
	entryPoints: [join(here, 'entry.ts')],
	absWorkingDir: here,
	bundle: true,
	format: 'iife',
	globalName: '__monacoCore',
	target: 'es2022',
	minify: true,
	legalComments: 'none',
	write: false,
	logLevel: 'warning',
	logOverride: { 'empty-glob': 'error', 'import-is-undefined': 'error', 'unsupported-require-call': 'error' },
	alias: { vs: join(here, 'src/vs') },
	tsconfigRaw: { compilerOptions: { experimentalDecorators: true, useDefineForClassFields: false, target: 'es2022' } },
	loader: { '.css': 'empty', '.ttf': 'empty', '.svg': 'empty', '.png': 'empty', '.mp3': 'empty' },
	metafile: true
});
if (result.warnings.length) fail(`${result.warnings.length} esbuild warnings, first: ${result.warnings[0].text}`);
if (result.outputFiles.length !== 1) fail('expected one output file');
const bundle = result.outputFiles[0].text;
for (const name of EXPECTED_EXPORTS) {
	if (!new RegExp('\\b' + name + '\\b').test(bundle)) fail(`bundle does not mention ${name}`);
}

// 3. Wrap as the AMD module the prebuilt chunks import.
const assign = EXPECTED_EXPORTS.map((n) => `exports.${n}=__monacoCore.${n};`).join('');
const amd = `define(${JSON.stringify(amdId)},["exports"],(function(exports){"use strict";${bundle}\n${assign}}));\n`;
writeFileSync(join(outDir, chunkFile), amd);
const inputs = Object.keys(result.metafile.inputs).length;
console.log(`monaco fork: ${chunkFile} replaced (${amdId}); ${inputs} source files, ${(original.length / 1e6).toFixed(2)} MB -> ${(amd.length / 1e6).toFixed(2)} MB`);
if (!statSync(join(outDir, chunkFile)).size) fail('empty output');
