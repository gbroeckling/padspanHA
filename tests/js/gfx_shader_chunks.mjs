// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The three.js shader pieces PadSpan relies on, checked against the vendored
// three.js (vendor/three/three.module.min.js) itself (graphics review stage 0,
// test 4; tests/test_gfx_shader_chunks.py builds the list from the source).
//
//   includes  every #include <name> in PadSpan's own GLSL is a ShaderChunk
//   patches   each onBeforeCompile replace: its target is in that material's
//             ShaderLib program, and every three.js name its injected GLSL
//             uses (diffuseColor, vColor, instanceColor ...) is declared before
//             the target, in the program or in three's own prefix; every
//             #ifdef it tests is one three.js sets
//
// usage: gfx_shader_chunks.mjs <www/padspan-ha dir> <list.json>
//   list.json: {includes: [name], patches: [{id, lib, stage, target, uses, macros}]}
// prints one JSON line: { revision, failures: [...], checked: n }

import { readFileSync } from "node:fs";
import { pathToFileURL } from "node:url";
import { join } from "node:path";

const [WWW, LIST] = process.argv.slice(2);
if (!WWW || !LIST) { console.error("usage: gfx_shader_chunks.mjs <www/padspan-ha dir> <list.json>"); process.exit(2); }
const file = join(WWW, "vendor", "three", "three.module.min.js");
const T = await import(pathToFileURL(file).href);
const SRC = readFileSync(file, "utf8");
const list = JSON.parse(readFileSync(LIST, "utf8"));
const failures = [];
let checked = 0;

for (const name of list.includes) {
  checked++;
  if (typeof T.ShaderChunk[name] !== "string") failures.push({ check: "include", name, detail: "no such ShaderChunk in this three.js" });
}

const word = (name) => new RegExp(`(^|[^A-Za-z0-9_])${name}([^A-Za-z0-9_]|$)`);
// Expand every #include <x> but the one patched, so the target stays findable.
function expand(text, keep, depth = 0){
  if (depth > 8) return text;
  return text.replace(/#include <(\w+)>/g, (m, n) => (`#include <${n}>` === keep || typeof T.ShaderChunk[n] !== "string" ? m : expand(T.ShaderChunk[n], keep, depth + 1)));
}
// Declared by three's WebGLProgram prefix (attributes, uniforms) or set as a define by it.
const inPrefix = (name) => new RegExp(`(uniform|attribute)\\s+\\w+\\s+${name}\\s*;`).test(SRC);
const isMacro = (name) => SRC.includes(`#define ${name}`);

for (const p of list.patches) {
  checked++;
  const lib = T.ShaderLib[p.lib];
  if (!lib) { failures.push({ check: "patch", id: p.id, detail: `no ShaderLib.${p.lib}` }); continue; }
  const prog = lib[`${p.stage}Shader`];
  const at = prog.indexOf(p.target);
  if (at < 0) { failures.push({ check: "patch", id: p.id, detail: `ShaderLib.${p.lib}.${p.stage}Shader has no ${p.target}: the replace would do nothing` }); continue; }
  const before = expand(prog.slice(0, at), p.target);
  for (const name of p.uses) {
    if (!word(name).test(before) && !inPrefix(name)) failures.push({ check: "patch", id: p.id, detail: `${name} is not declared before ${p.target} in ShaderLib.${p.lib}.${p.stage}Shader` });
  }
  for (const m of p.macros) {
    if (!isMacro(m)) failures.push({ check: "patch", id: p.id, detail: `#ifdef ${m}: three.js never sets it` });
  }
}

console.log(JSON.stringify({ revision: T.REVISION, failures, checked }));
