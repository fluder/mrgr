#!/usr/bin/env node
/*
 * Class member order check (TypeScript), uses only the `typescript` package.
 *
 * Order inside a class:
 *   1. constructor
 *   2. public methods / accessors / arrow-function properties
 *   3. non-public ones (`private`, `protected`, `#name`)
 * Inside each section, members whose names start with the same word
 * (leading lowercase run of the camelCase name: getFooBar -> "get") must be
 * contiguous when there are two or more of them. Groups keep first-appearance
 * order. Plain fields, static blocks and other elements are not checked and
 * never move. A bare leading `_` without a keyword counts as public.
 *
 * Skip a class: put `member-order: ignore` in a comment on the line with the
 * `class` keyword (or in the comment right above it).
 *
 * Usage: node tools/check-member-order.js [--fix] [paths...]
 *   default path: the frontend folder; generated app_store/agent and
 *   app_store/errors are excluded.
 * Exit code 1 when violations remain.
 */
'use strict';

const fs = require('fs');
const path = require('path');
const ts = require('typescript');

const ROOT = path.resolve(__dirname, '..');
const SKIP_DIRS = new Set(['node_modules', 'static', 'monaco_fork', '.git']);
const SKIP_PATHS = ['app_store/agent', 'app_store/errors'].map((p) => path.join(ROOT, p));
const IGNORE_MARK = 'member-order: ignore';

const SECTION_CTOR = 0;
const SECTION_PUBLIC = 1;
const SECTION_PRIVATE = 2;
const SECTION_NAMES = ['constructor', 'public', 'non-public'];

function listFiles(target, out) {
  const st = fs.statSync(target);
  if (st.isFile()) {
    out.push(target);
    return;
  }
  if (SKIP_PATHS.includes(target)) return;
  for (const name of fs.readdirSync(target).sort()) {
    if (SKIP_DIRS.has(name)) continue;
    const full = path.join(target, name);
    const s = fs.statSync(full);
    if (s.isDirectory()) listFiles(full, out);
    else if (/\.tsx?$/.test(name) && !name.endsWith('.d.ts')) out.push(full);
  }
}

function modifierKinds(node) {
  const mods = ts.canHaveModifiers(node) ? ts.getModifiers(node) || [] : [];
  return mods.map((m) => m.kind);
}

function isFunctionProp(node) {
  return (
    ts.isPropertyDeclaration(node) &&
    node.initializer &&
    (ts.isArrowFunction(node.initializer) || ts.isFunctionExpression(node.initializer))
  );
}

function isMovable(node) {
  return (
    ts.isConstructorDeclaration(node) ||
    ts.isMethodDeclaration(node) ||
    ts.isGetAccessorDeclaration(node) ||
    ts.isSetAccessorDeclaration(node) ||
    isFunctionProp(node)
  );
}

function memberName(node) {
  if (ts.isConstructorDeclaration(node)) return 'constructor';
  const n = node.name;
  if (!n) return null;
  if (ts.isComputedPropertyName(n)) return null;
  return n.text !== undefined ? n.text : n.getText();
}

function sectionOf(node) {
  if (ts.isConstructorDeclaration(node)) return SECTION_CTOR;
  if (node.name && ts.isPrivateIdentifier(node.name)) return SECTION_PRIVATE;
  const kinds = modifierKinds(node);
  if (kinds.includes(ts.SyntaxKind.PrivateKeyword) || kinds.includes(ts.SyntaxKind.ProtectedKeyword)) {
    return SECTION_PRIVATE;
  }
  return SECTION_PUBLIC;
}

function prefixOf(name) {
  if (name === null || name === 'constructor') return null;
  const m = /^[#_$]*([a-z]+)/.exec(name);
  return m ? m[1] : null;
}

function classHasIgnore(sf, cls) {
  const text = sf.text;
  const kw = cls.getChildren(sf).find((c) => c.kind === ts.SyntaxKind.ClassKeyword);
  const pos = (kw || cls).getStart(sf);
  const lineStart = text.lastIndexOf('\n', pos - 1) + 1;
  let lineEnd = text.indexOf('\n', pos);
  if (lineEnd < 0) lineEnd = text.length;
  if (text.slice(lineStart, lineEnd).includes(IGNORE_MARK)) return true;
  // comment-only line right above
  const prevEnd = lineStart - 1;
  if (prevEnd > 0) {
    const prevStart = text.lastIndexOf('\n', prevEnd - 1) + 1;
    const prev = text.slice(prevStart, prevEnd).trim();
    if (/^(\/\/|\/\*|\*)/.test(prev) && prev.includes(IGNORE_MARK)) return true;
  }
  return false;
}

/** Analyse one class; returns {order, violations, sortedIdx} or null. */
function analyse(sf, cls) {
  const members = cls.members.slice();
  const movIdx = [];
  members.forEach((m, i) => {
    if (isMovable(m)) movIdx.push(i);
  });
  if (movIdx.length < 2) return null;

  // units: same static-ness + name merge (accessor pairs, overloads)
  const units = []; // {key, section, prefix, first, members: [memberIdx]}
  const byKey = new Map();
  movIdx.forEach((mi) => {
    const m = members[mi];
    const name = memberName(m);
    const isStatic = modifierKinds(m).includes(ts.SyntaxKind.StaticKeyword);
    const key = name === null ? `#anon${mi}` : `${isStatic ? 's' : 'i'}:${name}`;
    let u = byKey.get(key);
    if (!u) {
      u = { key, name, section: sectionOf(m), prefix: prefixOf(name), first: movIdx.indexOf(mi), members: [] };
      byKey.set(key, u);
      units.push(u);
    }
    u.members.push(mi);
  });

  // groups: (section, prefix) with >= 2 units
  const groupCount = new Map();
  for (const u of units) {
    if (u.prefix === null) continue;
    const g = `${u.section}|${u.prefix}`;
    groupCount.set(g, (groupCount.get(g) || 0) + 1);
  }
  const groupFirst = new Map();
  for (const u of units) {
    if (u.prefix !== null && groupCount.get(`${u.section}|${u.prefix}`) >= 2) {
      const g = `${u.section}|${u.prefix}`;
      if (!groupFirst.has(g)) groupFirst.set(g, u.first);
    }
  }
  for (const u of units) {
    const g = `${u.section}|${u.prefix}`;
    u.group = u.prefix !== null && groupFirst.has(g) ? g : null;
    u.sortKey = [u.section, u.group ? groupFirst.get(g) : u.first, u.first];
  }
  const sortedUnits = units.slice().sort((a, b) => {
    for (let i = 0; i < 3; i++) if (a.sortKey[i] !== b.sortKey[i]) return a.sortKey[i] - b.sortKey[i];
    return 0;
  });
  // member-level new order (movable member indices, original order inside a unit)
  const newOrder = [];
  for (const u of sortedUnits) for (const mi of u.members) newOrder.push(mi);
  const same = newOrder.every((mi, i) => mi === movIdx[i]);

  const violations = [];
  const lineOf = (m) => sf.getLineAndCharacterOfPosition(m.getStart(sf)).line + 1;
  if (!same) {
    // public/private/constructor order
    let maxSection = -1;
    for (const u of units.slice().sort((a, b) => a.first - b.first)) {
      if (u.section < maxSection) {
        const m = members[u.members[0]];
        violations.push({
          line: lineOf(m),
          msg: `${SECTION_NAMES[u.section]} member '${u.name}' comes after a ${SECTION_NAMES[maxSection]} member`,
        });
      }
      maxSection = Math.max(maxSection, u.section);
    }
    // groups split: units of one group must be adjacent among the units of their section
    const bySection = new Map();
    for (const u of units.slice().sort((a, b) => a.first - b.first)) {
      if (!bySection.has(u.section)) bySection.set(u.section, []);
      bySection.get(u.section).push(u);
    }
    for (const list of bySection.values()) {
      const seenClosed = new Set();
      let current = null;
      for (const u of list) {
        const g = u.group;
        if (g !== current) {
          if (current) seenClosed.add(current);
          current = g;
          if (g && seenClosed.has(g)) {
            violations.push({
              line: lineOf(members[u.members[0]]),
              msg: `'${u.name}' is separated from the other '${u.prefix}...' members`,
            });
          }
        }
      }
    }
    if (!violations.length) {
      violations.push({ line: lineOf(cls), msg: 'members are not in the expected order' });
    }
  }
  return { members, movIdx, newOrder, violations, same };
}

function visitClasses(sf, cb) {
  const out = [];
  (function walk(n) {
    ts.forEachChild(n, walk);
    if (ts.isClassDeclaration(n) || ts.isClassExpression(n)) out.push(n); // post-order: inner first
  })(sf);
  out.forEach(cb);
}

/** Text blocks of every member, tiling the class body. */
function blocks(sf, members) {
  const text = sf.text;
  const starts = members.map((m) => {
    const trailing = ts.getTrailingCommentRanges(text, m.getFullStart()) || [];
    return trailing.length ? trailing[trailing.length - 1].end : m.getFullStart();
  });
  return members.map((m, i) => {
    let end;
    if (i + 1 < members.length) end = starts[i + 1];
    else {
      const tr = ts.getTrailingCommentRanges(text, m.end) || [];
      end = tr.length ? tr[tr.length - 1].end : m.end;
    }
    return { start: starts[i], end };
  });
}

/** Returns new source for the class, or {error}. */
function fixClass(sf, cls, info) {
  const { members, movIdx, newOrder } = info;
  // safety: arrow props used by plain field initialisers must stay before them
  const pos = new Map(); // member idx -> new position among all members
  const slotOrder = members.map((_, i) => i);
  movIdx.forEach((slot, k) => {
    slotOrder[slot] = newOrder[k];
  });
  slotOrder.forEach((mi, newPos) => pos.set(mi, newPos));
  for (let fi = 0; fi < members.length; fi++) {
    const f = members[fi];
    if (isMovable(f) || !ts.isPropertyDeclaration(f) || !f.initializer) {
      if (!(ts.isClassStaticBlockDeclaration(f))) continue;
    }
    const body = (ts.isClassStaticBlockDeclaration(f) ? f : f.initializer).getText(sf);
    for (let ai = 0; ai < fi; ai++) {
      const a = members[ai];
      if (!isFunctionProp(a)) continue;
      const nm = memberName(a);
      if (!nm) continue;
      const esc = nm.replace(/[$]/g, '\\$');
      if (new RegExp(`\\.#?${esc}\\b`).test(body) && pos.get(ai) > pos.get(fi)) {
        return { error: `property '${nm}' is used by the initialiser of a field; not moved` };
      }
    }
  }
  const bl = blocks(sf, members);
  const text = sf.text;
  const pieces = slotOrder.map((mi) => text.slice(bl[mi].start, bl[mi].end));
  const start = bl[0].start;
  const end = bl[bl.length - 1].end;
  return { text: text.slice(0, start) + pieces.join('') + text.slice(end) };
}

function checkSource(file, source, fix) {
  const reports = [];
  let current = source;
  const unfixable = new Set();
  for (let round = 0; round < 500; round++) {
    const kind = file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS;
    const sf = ts.createSourceFile(file, current, ts.ScriptTarget.Latest, true, kind);
    let target = null;
    const found = [];
    visitClasses(sf, (cls) => {
      if (classHasIgnore(sf, cls)) return;
      const info = analyse(sf, cls);
      if (!info || info.same) return;
      const id = `${cls.getStart(sf)}`;
      found.push({ cls, info, id });
    });
    if (!found.length) return { reports, source: current };
    if (!fix) {
      for (const f of found) for (const v of f.info.violations) reports.push({ file, ...v });
      return { reports, source: current };
    }
    const next = found.find((f) => !unfixable.has(f.id));
    if (!next) {
      for (const f of found) {
        for (const v of f.info.violations) reports.push({ file, ...v });
      }
      return { reports, source: current };
    }
    const res = fixClass(sf, next.cls, next.info);
    if (res.error) {
      unfixable.add(next.id);
      const line = sf.getLineAndCharacterOfPosition(next.cls.getStart(sf)).line + 1;
      reports.push({ file, line, msg: `cannot auto-fix: ${res.error}` });
      continue;
    }
    if (res.text === current) {
      unfixable.add(next.id);
      continue;
    }
    current = res.text;
  }
  throw new Error(`too many fix rounds in ${file}`);
}

function main() {
  const args = process.argv.slice(2);
  const fix = args.includes('--fix');
  const targets = args.filter((a) => !a.startsWith('--')).map((a) => path.resolve(a));
  const files = [];
  for (const t of targets.length ? targets : [ROOT]) listFiles(t, files);
  let bad = 0;
  let changed = 0;
  for (const file of files) {
    const source = fs.readFileSync(file, 'utf8');
    if (!/\bclass\b/.test(source)) continue;
    const { reports, source: out } = checkSource(file, source, fix);
    if (fix && out !== source) {
      fs.writeFileSync(file, out);
      changed++;
    }
    for (const r of reports) {
      bad++;
      console.log(`${path.relative(process.cwd(), r.file)}:${r.line}: ${r.msg}`);
    }
  }
  if (fix) console.log(`fixed files: ${changed}`);
  if (bad) {
    console.log(`${bad} member order problem(s)`);
    process.exit(1);
  }
}

main();
