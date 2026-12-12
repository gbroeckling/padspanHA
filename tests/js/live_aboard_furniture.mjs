// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Live Aboard's furniture builders (views/live_aboard_furniture.js), run for
// real with the bundled three.js.
//
//   api      the exports, FURNITURE well-formed (defaults inside ranges,
//            categories and groups from the closed lists, size hints valid)
//   recipe   defaultRecipe complete; clampRecipe keeps unknown keys, clamps
//            numbers, fixes bad choices and colours, never refuses
//   build    every kind across its parameter range (each number at min, mid
//            and max, each choice, each yes/no, the smallest and biggest box,
//            seeded mixes), Low and High: no throw, a finite non-empty box
//            inside width × depth × height (+1 mm), no face turned inward,
//            the triangle budget, the live parts its kind needs
//   front    the front toward +z where a kind has one
//   unknown  an unknown kind is a box of its size
//   dispose  what a piece made is freed; a shared look only once no piece
//            uses it, so nothing outlives the pieces
//   figure   the people figure across its range, feet at 0, facing +z
//
// usage: live_aboard_furniture.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: result}, failures: [...], stats: {...} }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { createHash } from "node:crypto";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: live_aboard_furniture.mjs <www/padspan-ha dir>"); process.exit(2); }
const THREE = await import(pathToFileURL(join(WWW, "vendor", "three", "three.module.min.js")).href);
const F = await import(pathToFileURL(join(WWW, "views", "live_aboard_furniture.js")).href);
const P = await import(pathToFileURL(join(WWW, "views", "live_aboard_pieces.js")).href);

const failures = [];
const cases = {};
const stats = {};
const check = (name, ok, detail) => {
  cases[name] = (cases[name] ?? true) && !!ok;
  if (!ok && failures.length < 400) failures.push({ name, detail: detail === undefined ? null : detail });
};
const tryCase = (name, fn) => { try { fn(); } catch (e) { check(name, false, String(e && e.stack || e).slice(0, 900)); } };

const CATEGORIES = ["seating", "sleeping", "tables", "storage", "lighting", "media", "decor", "outdoor", "appliance", "kids",
                    "pets", "office", "bath", "kitchen", "device", "other"];
const GROUPS = ["furniture", "device", "tag", "scanner", "house"];   // house: stairs (Build ▾ → House)
const LIVE = { glow: "glow", screen: "screen", spin: "spin", run: "run", dock: "dock", warm: "warm", charge: "glow" };
const PART_KEYS = ["glow", "screen", "spin", "run", "dock", "warm"];
const STARTERS = ["sofa", "bed", "table", "chair", "desk", "dresser", "tv", "lamp"];
const DIMS = ["width_m", "depth_m", "height_m"];
const BUDGET = { low: 1500, high: 5000 };
const FIGURE_BUDGET = { low: 5200, high: 16000 };
const EPS = 1e-3;

// ── api ─────────────────────────────────────────────────────────────────────
tryCase("api: the exports are there", () => {
  const want = { FURNITURE_KINDS: "object", FURNITURE: "object", defaultRecipe: "function", clampRecipe: "function",
                 pieceSize: "function", buildPiece: "function", disposePiece: "function", FIGURE: "object", buildFigure: "function" };
  const got = Object.fromEntries(Object.keys(want).map((k) => [k, typeof F[k]]));
  check("api: the exports are there", JSON.stringify(got) === JSON.stringify(want), got);
});
tryCase("api: tags and scanners", () => {
  const T = F.FURNITURE.tag, Sc = F.FURNITURE.scanner;
  const forms = (d) => d && JSON.stringify(d.params.find((s) => s.key === "form").choices);
  check("api: tags and scanners", T && T.group === "tag" && forms(T) === JSON.stringify(["puck", "card", "fob", "phone"])
    && Sc && Sc.group === "scanner" && forms(Sc) === JSON.stringify(["box", "board"])
    && Sc.params.some((s) => s.key === "antenna" && s.type === "bool") && T.live === null && Sc.live === null
    && !F.FURNITURE_KINDS.includes("tag") && !F.FURNITURE_KINDS.includes("scanner"), { T, Sc });
});
tryCase("api: the Build menu", () => {
  const k = F.FURNITURE_KINDS;
  const bad = k.filter((x) => !F.FURNITURE[x] || !["furniture", "device"].includes(F.FURNITURE[x].group));
  const starters = STARTERS.filter((s) => F.FURNITURE[s]);
  check("api: the Build menu", Array.isArray(k) && new Set(k).size === k.length && !bad.length
    && JSON.stringify(k.slice(0, starters.length)) === JSON.stringify(starters) && k.includes("other"), { k, bad });
});
// Kitchen, L-shaped closes its corner (2026-11-19): each of its runs along the
// back wall, laid from the far end, is closed up to the corner with base or
// wall units, a recipe its builder keeps, as narrow and as wide as the
// builder makes that kind (the build cases build every width between).
tryCase("api: Kitchen, L-shaped closes its corner with units its builder makes, as narrow and as wide as it makes them", () => {
  const name = "api: Kitchen, L-shaped closes its corner with units its builder makes, as narrow and as wide as it makes them";
  const set = (F.ROOM_SETS || []).find((s) => s.id === "kitchen_l"), rows = set ? set.rows.filter((r) => r.fill) : [];
  const ok = (r) => { const f = r.fill, d = F.FURNITURE[f.r && f.r.kind];
    return r.from === "end" && !!d && f.min === d.size.width_m[0] && f.max === d.size.width_m[1] && JSON.stringify(F.clampRecipe(f.r)) === JSON.stringify(f.r); };
  check(name, rows.map((r) => r.fill.r.kind).join() === "base_cabinet,wall_cabinet" && rows.every(ok), rows);
});
const paramOk = (s) => {
  const base = typeof s.key === "string" && /^[a-z][a-z0-9_]*$/.test(s.key) && typeof s.label === "string" && s.label.length > 0;
  if (s.type === "int" || s.type === "num") {
    return base && Number.isFinite(s.min) && Number.isFinite(s.max) && s.min < s.max && s.step > 0 && s.def >= s.min && s.def <= s.max
      && (s.type === "num" || (Number.isInteger(s.min) && Number.isInteger(s.max) && Number.isInteger(s.def) && s.step === 1));
  }
  if (s.type === "choice") return base && Array.isArray(s.choices) && s.choices.length >= 2 && s.choices.includes(s.def)
    && s.choices.every((c) => typeof c === "string" && /^[a-z][a-z0-9_ -]*$/.test(c));       // a word like a key (single_bar)
  if (s.type === "bool") return base && typeof s.def === "boolean";
  return false;
};
for (const [kind, def] of Object.entries(F.FURNITURE)) {
  tryCase(`api: ${kind} is well-formed`, () => {
    const name = `api: ${kind} is well-formed`;
    check(name, typeof def.name === "string" && def.name.length > 0, "name");
    check(name, GROUPS.includes(def.group), def.group);
    check(name, CATEGORIES.includes(def.category), def.category);
    check(name, def.live === null || Object.keys(LIVE).includes(def.live), def.live);
    check(name, def.group === "furniture" ? true : def.live === null || def.group === "device", "only devices have live");
    check(name, Array.isArray(def.colors) && def.colors.length >= 1 && def.colors.every((c) => /^#[0-9a-f]{6}$/.test(c))
      && Array.isArray(def.colorNames) && def.colorNames.length === def.colors.length, def.colors);
    for (const k of DIMS) {
      const r = def.size[k];
      check(name, Array.isArray(r) && r.length === 3 && r[0] > 0 && r[0] < r[1] && r[2] >= r[0] && r[2] <= r[1], { k, r });
    }
    check(name, Array.isArray(def.params) && def.params.length <= 8, "one screen of sliders");
    const keys = new Set();
    for (const s of def.params) {
      check(name, paramOk(s), s);
      check(name, !keys.has(s.key), `duplicate ${s.key}`);
      keys.add(s.key);
      check(name, !DIMS.includes(s.key), `${s.key} restates a size`);
      if (s.sizes) {
        for (const [v, hint] of Object.entries(s.sizes)) {
          const okV = s.type === "choice" ? s.choices.includes(v) : s.type === "bool" ? v === "true" || v === "false"
            : Number.isInteger(+v) && +v >= s.min && +v <= s.max;
          check(name, okV, { key: s.key, v });
          for (const [dk, dv] of Object.entries(hint)) {
            check(name, DIMS.includes(dk) && dv >= def.size[dk][0] && dv <= def.size[dk][1], { key: s.key, v, dk, dv });
          }
        }
      }
    }
    JSON.stringify(def);   // plain data
  });
}

// ── recipe ──────────────────────────────────────────────────────────────────
tryCase("recipe: defaultRecipe has every default", () => {
  for (const [kind, def] of Object.entries(F.FURNITURE)) {
    const r = F.defaultRecipe(kind);
    const okP = def.params.every((s) => r.params[s.key] === s.def) && Object.keys(r.params).length === def.params.length;
    check("recipe: defaultRecipe has every default", r.kind === kind && okP && JSON.stringify(r.colors) === JSON.stringify(def.colors)
      && DIMS.every((k) => r[k] === def.size[k][2]) && JSON.stringify(F.clampRecipe(r)) === JSON.stringify(r), { kind, r });
  }
});
tryCase("recipe: clampRecipe keeps what it does not know", () => {
  const src = { kind: "sofa", params: { seats: 2, mystery: { a: [1, 2] }, glow: "x" }, colors: ["#112233", "#445566", "#778899"],
                width_m: 2, depth_m: 0.9, height_m: 0.8, details: { title: "Grey sofa", rooms: ["living"] }, later: 7 };
  const before = JSON.stringify(src);
  const r = F.clampRecipe(src);
  check("recipe: clampRecipe keeps what it does not know", r.params.mystery.a[1] === 2 && r.params.glow === "x" && r.later === 7
    && r.details.title === "Grey sofa" && r.details.rooms[0] === "living" && r.colors.length === 3 && r.colors[2] === "#778899"
    && JSON.stringify(src) === before && r.params !== src.params, r);
});
tryCase("recipe: clampRecipe clamps numbers and fixes choices", () => {
  const def = F.FURNITURE.sofa;
  const r = F.clampRecipe({ kind: "Sofa ", params: { seats: 99, arms: "Rolled", seat_h_m: "0.4", legs: "gold", cushions: 2.6 },
                            colors: ["#ABC", "red"], width_m: -3, depth_m: "deep", height_m: 1e9 });
  check("recipe: clampRecipe clamps numbers and fixes choices", r.kind === "sofa" && r.params.seats === 4 && r.params.arms === "rolled"
    && r.params.seat_h_m === 0.4 && r.params.legs === def.params.find((s) => s.key === "legs").def && r.params.cushions === 3
    && r.colors[0] === "#aabbcc" && r.colors[1] === def.colors[1] && r.width_m === def.size.width_m[0]
    && r.depth_m === def.size.depth_m[2] && r.height_m === def.size.height_m[1], r);
  const b = F.clampRecipe({ kind: "bed", params: { footboard: "true", size: null } });
  check("recipe: clampRecipe clamps numbers and fixes choices", b.params.footboard === true && b.params.size === "queen", b);
  const n = F.clampRecipe({ kind: "sofa", params: { seats: NaN, seat_h_m: Infinity }, width_m: NaN });
  check("recipe: clampRecipe clamps numbers and fixes choices", n.params.seats === 3 && n.params.seat_h_m === 0.44
    && n.width_m === def.size.width_m[2] && JSON.stringify(n).indexOf("null") < 0, n);
});
tryCase("recipe: nothing is ever refused", () => {
  for (const bad of [null, undefined, 42, "sofa", [], { kind: 7 }, { kind: "" }, { kind: "constructor" }, { kind: "__proto__" },
                     { kind: "toString", params: [], colors: "x" }, JSON.parse('{"kind":"sofa","__proto__":{"x":1},"params":{"__proto__":{"y":2}}}')]) {
    const r = F.clampRecipe(bad);
    const ok = r && typeof r.kind === "string" && DIMS.every((k) => Number.isFinite(r[k]) && r[k] > 0)
      && Array.isArray(r.colors) && r.colors.length >= 1 && typeof r.params === "object" && !Array.isArray(r.params)
      && Object.getPrototypeOf(r) === Object.prototype && Object.getPrototypeOf(r.params) === Object.prototype;
    check("recipe: nothing is ever refused", ok, { bad: String(bad && JSON.stringify(bad)), r });
    const g = F.buildPiece(THREE, bad, { quality: "low" });
    check("recipe: nothing is ever refused", g && g.isGroup, String(bad));
    F.disposePiece(g);
  }
});
// A stair style a newer version made (a short lowercase word) is kept by an
// edit here and drawn closed; anything else becomes closed.
tryCase("recipe: a newer stair style is kept and drawn closed", () => {
  const keep = F.clampRecipe({ kind: "stairs", params: { style: "glass" } }), junk = F.clampRecipe({ kind: "stairs", params: { style: "Glass!" } });
  const L0 = F.stairFlights({ w: 1, d: 3, h: 2.8 }, keep.params);
  check("recipe: a newer stair style is kept and drawn closed", keep.params.style === "glass" && junk.params.style === "closed" && L0.style === "closed"
    && F.clampRecipe({ kind: "sofa", params: { arms: "glass" } }).params.arms !== "glass", { keep: keep.params.style, junk: junk.params.style, drawn: L0.style });
});
tryCase("recipe: pieceSize is the clamped box", () => {
  const s = F.pieceSize({ kind: "bed", width_m: 50, depth_m: 1.9, height_m: "x" });
  const d = F.FURNITURE.bed.size;
  check("recipe: pieceSize is the clamped box", s.w === d.width_m[1] && s.d === 1.9 && s.h === d.height_m[2], s);
});
tryCase("recipe: clamping twice changes nothing", () => {
  let n = 0;
  for (const kind of Object.keys(F.FURNITURE)) {
    for (const [, r] of variants(kind)) {
      const a = F.clampRecipe(r), b = F.clampRecipe(a);
      if (JSON.stringify(a) !== JSON.stringify(b)) { check("recipe: clamping twice changes nothing", false, { kind, a, b }); return; }
      n++;
    }
  }
  check("recipe: clamping twice changes nothing", n > 0, n);
});

// ── build ───────────────────────────────────────────────────────────────────
function rng(seed){ let s = seed >>> 0; return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296); }
function variants(kind){
  const def = F.FURNITURE[kind], base = F.defaultRecipe(kind), out = [["default", base]];
  const valsOf = (s) => s.type === "choice" ? s.choices : s.type === "bool" ? [false, true]
    : [s.min, s.type === "int" ? Math.round((s.min + s.max) / 2) : (s.min + s.max) / 2, s.max];
  const withP = (r, k, v) => ({ ...r, params: { ...r.params, [k]: v } });
  for (const s of def.params) for (const v of valsOf(s)) out.push([`${s.key}=${v}`, withP(base, s.key, v)]);
  for (const k of DIMS) {
    const [mn, mx] = def.size[k];
    for (const v of [mn, (mn + mx) / 2, mx]) out.push([`${k}=${+v.toFixed(4)}`, { ...base, [k]: v }]);
  }
  const box = (r, end) => ({ ...r, ...Object.fromEntries(DIMS.map((k) => [k, def.size[k][end]])) });
  // Every choice and yes/no in the smallest and the biggest box.
  for (const s of def.params) {
    if (s.type !== "choice" && s.type !== "bool") continue;
    for (const v of valsOf(s)) { out.push([`${s.key}=${v} small`, box(withP(base, s.key, v), 0)]); out.push([`${s.key}=${v} big`, box(withP(base, s.key, v), 1)]); }
  }
  const ends = (end) => {
    const p = {};
    for (const s of def.params) p[s.key] = s.type === "choice" ? s.choices[end ? s.choices.length - 1 : 0] : s.type === "bool" ? !!end : end ? s.max : s.min;
    return box({ ...base, params: p }, end);
  };
  out.push(["all min", ends(0)], ["all max", ends(1)]);
  const R = rng(kind.length * 7919 + kind.charCodeAt(0));
  for (let i = 0; i < 16; i++) {
    const p = {};
    for (const s of def.params) {
      const vs = valsOf(s);
      p[s.key] = s.type === "num" ? s.min + (s.max - s.min) * R() : s.type === "int" ? s.min + Math.floor(R() * (s.max - s.min + 1)) : vs[Math.floor(R() * vs.length)];
    }
    const r = { ...base, params: p };
    for (const k of DIMS) r[k] = def.size[k][0] + (def.size[k][1] - def.size[k][0]) * R();
    out.push([`mix ${i}`, r]);
  }
  // Sectional sofas (2026-11-30): every shape, small to the biggest box, each arm and leg style, the run and the
  // returns at their ends.
  if (kind === "sofa") {
    const looks = [["none", "none"], ["rolled", "tapered"], ["wide", "block"], ["slim", "metal"]];
    for (const sectional of ["l_left", "l_right", "u"]) for (const [w, d] of [[2.6, 1.7], [5, 3], [1.6, 1.1], [3.2, 2.0], [2.0, 1.4]]) {
      for (const [arms, legs] of looks) {
        out.push([`${sectional} ${w}x${d} ${arms} ${legs}`, { ...base, width_m: w, depth_m: d, params: { ...base.params, sectional, arms, legs, seats: 4, cushions: 4 } }]);
      }
      for (const [rd, rw] of [[0.6, 0.6], [1.2, 1.2], [0.6, 1.2], [1.2, 0.6]]) {
        out.push([`${sectional} ${w}x${d} run ${rd} return ${rw}`, { ...base, width_m: w, depth_m: d, height_m: 1.1,
          params: { ...base.params, sectional, run_d_m: rd, return_w_m: rw, arms: "rolled", seats: 1, cushions: 1 } }]);
      }
    }
  }
  return out;
}

function meshesOf(g){ const out = []; g.traverse((o) => { if (o.isMesh) out.push(o); }); return out; }
function trianglesOf(g){ let n = 0; for (const m of meshesOf(g)) n += (m.geometry.index ? m.geometry.index.count : m.geometry.attributes.position.count) / 3; return n; }
function boundsOf(g){ g.updateMatrixWorld(true); return new THREE.Box3().setFromObject(g); }
// Faces turned inward: a triangle whose winding disagrees with its own normals.
function inwardFaces(g){
  let bad = 0, total = 0;
  const a = new THREE.Vector3(), b = new THREE.Vector3(), c = new THREE.Vector3(), n = new THREE.Vector3(), t = new THREE.Vector3();
  for (const m of meshesOf(g)) {
    const pos = m.geometry.attributes.position, nor = m.geometry.attributes.normal, idx = m.geometry.index;
    if (!pos || !nor || !m.geometry.attributes.uv) return { bad: -1, total };
    const count = idx ? idx.count : pos.count;
    for (let i = 0; i < count; i += 3) {
      const ia = idx ? idx.getX(i) : i, ib = idx ? idx.getX(i + 1) : i + 1, ic = idx ? idx.getX(i + 2) : i + 2;
      if (ia >= pos.count || ib >= pos.count || ic >= pos.count) return { bad: -2, total };
      a.fromBufferAttribute(pos, ia); b.fromBufferAttribute(pos, ib); c.fromBufferAttribute(pos, ic);
      t.subVectors(c, b); n.subVectors(a, b).cross(t);      // (a-b) × (c-b) = -(b-a) × (c-a)
      const area = n.length();
      if (area < 1e-10) continue;
      total++;
      const vn = new THREE.Vector3().fromBufferAttribute(nor, ia).add(t.fromBufferAttribute(nor, ib)).add(new THREE.Vector3().fromBufferAttribute(nor, ic));
      if (-n.dot(vn) < 0) bad++;
    }
  }
  return { bad, total };
}
function partsOk(def, parts){
  const keys = Object.keys(parts);
  if (!keys.every((k) => PART_KEYS.includes(k))) return false;
  if (def.live === null) return keys.length === 0;
  const k = LIVE[def.live], v = parts[k];
  if (k === "glow" || k === "warm") return Array.isArray(v) && v.length > 0 && v.every((m) => m.isMesh && m.material.userData.ownPart);
  if (k === "screen") return v && v.isMesh && v.material.userData.ownPart;
  return v && v.isObject3D && meshesOf(v).length > 0;
}

for (const kind of Object.keys(F.FURNITURE)) {
  const def = F.FURNITURE[kind];
  const st = stats[kind] = { builds: 0, low: 0, high: 0 };
  tryCase(`build: ${kind}`, () => {
    for (const [label, recipe] of variants(kind)) {
      for (const quality of ["low", "high"]) {
        const where = `${label} (${quality})`;
        let g;
        try { g = F.buildPiece(THREE, recipe, { quality }); } catch (e) { check(`build: ${kind}`, false, { where, e: String(e.stack || e).slice(0, 500) }); continue; }
        st.builds++;
        const s = F.pieceSize(recipe), bb = boundsOf(g);
        const fin = [bb.min.x, bb.min.y, bb.min.z, bb.max.x, bb.max.y, bb.max.z].every(Number.isFinite);
        check(`build: ${kind}`, g.userData.fallback === false, { where, fallback: true });
        check(`build: ${kind}`, fin && !bb.isEmpty() && bb.max.x - bb.min.x > 0 && bb.max.y - bb.min.y > 0 && bb.max.z - bb.min.z > 0, { where, bb });
        // Stairs with a balustrade: it stands its full height over the top
        // flights, up into the floor reached's opening (no higher than a rail).
        const railUp = kind === "stairs" && !F.stairFlights(s, F.clampRecipe(recipe).params).plain ? F.STAIR_RAIL_M + 0.12 : 0;
        const inside = bb.min.x >= -s.w / 2 - EPS && bb.max.x <= s.w / 2 + EPS && bb.min.z >= -s.d / 2 - EPS && bb.max.z <= s.d / 2 + EPS
          && bb.min.y >= -EPS && bb.max.y <= s.h + railUp + EPS;
        check(`build: ${kind}`, inside, { where, s, min: bb.min, max: bb.max });
        const free = kind === "tv" && F.clampRecipe(recipe).params.unit === "none";   // a TV alone keeps its screen size
        // A round thing in a long, thin box fills its narrow side only; a
        // fan's blades sweep a circle, so a fan is held to its narrow side.
        const narrow = Math.min(s.w, s.d), long = Math.max(s.w, s.d) > 3 * narrow;
        const reach = kind === "fan" ? [narrow, narrow] : [s.w, s.d];
        const fills = free || ((long || (bb.max.x - bb.min.x >= reach[0] * 0.5 && bb.max.z - bb.min.z >= reach[1] * 0.5)) && bb.max.y - bb.min.y >= s.h * 0.5);
        check(`build: ${kind}`, fills, { where, s, min: bb.min, max: bb.max });
        const tris = trianglesOf(g);
        st[quality] = Math.max(st[quality], tris);
        check(`build: ${kind}`, tris <= BUDGET[quality], { where, tris });
        const inw = inwardFaces(g);
        check(`build: ${kind}`, inw.bad === 0 && inw.total > 0, { where, inw });
        check(`build: ${kind}`, partsOk(def, g.userData.parts), { where, parts: Object.keys(g.userData.parts) });
        check(`build: ${kind}`, meshesOf(g).length <= 14, { where, meshes: meshesOf(g).length });
        // The live parts the view moves are parts of their own: the blades
        // turn about their own z and stay inside the box a quarter turn on;
        // the machine that shakes and the robot that leaves are children.
        const P = g.userData.parts;
        if (P.spin) {
          P.spin.rotation.z += Math.PI / 2;
          const b2 = boundsOf(g);
          check(`build: ${kind}`, b2.min.x >= -s.w / 2 - EPS && b2.max.x <= s.w / 2 + EPS && b2.min.z >= -s.d / 2 - EPS && b2.max.z <= s.d / 2 + EPS
            && b2.min.y >= -EPS && b2.max.y <= s.h + EPS, { where, spin: true, min: b2.min, max: b2.max });
        }
        if (P.run) check(`build: ${kind}`, P.run.parent && meshesOf(P.run).length >= 1, { where, run: true });
        if (P.dock) check(`build: ${kind}`, P.dock.parent === g && P.dock !== g && meshesOf(P.dock).length >= 1, { where, dock: true });
        F.disposePiece(g);
      }
    }
  });
}

// ── front ───────────────────────────────────────────────────────────────────
const ray = new THREE.Raycaster();
function hitFrom(g, origin, dir){
  g.updateMatrixWorld(true);
  ray.set(origin, dir);
  ray.far = 100;
  const h = ray.intersectObject(g, true);
  return h.length ? h[0] : null;
}
const topAt = (g, x, z) => { const h = hitFrom(g, new THREE.Vector3(x, 20, z), new THREE.Vector3(0, -1, 0)); return h ? h.point.y : -Infinity; };
const sameColour = (m, hex) => {
  const want = new THREE.Color(hex), c = m.material.color;
  return Math.abs(c.r - want.r) < 2e-3 && Math.abs(c.g - want.g) < 2e-3 && Math.abs(c.b - want.b) < 2e-3;
};
// The colour of the first thing a ray along z meets at (x, y): dir 1 comes from +z.
function colourFrom(g, x, y, dir){
  const h = hitFrom(g, new THREE.Vector3(x, y, dir * 20), new THREE.Vector3(0, 0, -dir));
  return h ? h.object.material.color.getHexString() : null;
}
// The share of rays along z over a grid of (x, y) whose first colour passes test.
function shows(g, xs, ys, dir, test){
  let n = 0, ok = 0;
  for (const x of xs) for (const y of ys) { const c = colourFrom(g, x, y, dir); if (c === null) continue; n++; if (test(c)) ok++; }
  return n ? ok / n : 0;
}
// How much deeper rays reach from +z than from −z, on average (metres).
function depthBias(g, s, xs, ys){
  let n = 0, sum = 0;
  for (const x of xs) for (const y of ys) {
    const f = hitFrom(g, new THREE.Vector3(x, y, 20), new THREE.Vector3(0, 0, -1)), b = hitFrom(g, new THREE.Vector3(x, y, -20), new THREE.Vector3(0, 0, 1));
    if (!f || !b) continue;
    n++; sum += (s.d / 2 - f.point.z) - (b.point.z + s.d / 2);
  }
  return n ? sum / n : 0;
}
const frontHitZ = (g, x, y) => { const h = hitFrom(g, new THREE.Vector3(x, y, 20), new THREE.Vector3(0, 0, -1)); return h ? h.point.z : Infinity; };
function centreOfColour(g, hex){
  g.updateMatrixWorld(true);
  const box = new THREE.Box3();
  for (const m of meshesOf(g)) if (sameColour(m, hex)) box.expandByObject(m);
  return box.isEmpty() ? null : box.getCenter(new THREE.Vector3());
}
// A kitchen unit, looked at between lo × h and hi × h: from +z mostly not
// its body, from −z all body (its second colour, "#000000" here).
function kitchenFront(g, s, lo, hi){
  const xs = [-0.37, -0.23, -0.11, 0.07, 0.19, 0.33].map((f) => f * s.w), ys = [0, 0.25, 0.5, 0.75, 1].map((f) => s.h * (lo + (hi - lo) * f));
  return shows(g, xs, ys, 1, (c) => c !== "000000") > 0.5 && shows(g, xs, ys, -1, (c) => c === "000000") > 0.9;
}
// A front probe per kind: true when the front faces +z. null: no front.
const FRONT = {
  // The back is the tall part at −z: straight down near the back hits higher than near the front.
  // A sectional is looked at along its run, between its returns (nothing stands in front of the run there).
  sofa: (g, s, r) => {
    const sec = F.sectionalOf(r.params, s.w, s.d);
    const a = sec && sec.sides.includes(-1) ? -s.w / 2 + sec.rw : -s.w / 2, b = sec && sec.sides.includes(1) ? s.w / 2 - sec.rw : s.w / 2;
    const xs = sec ? [0.3, 0.5, 0.7].map((f) => a + (b - a) * f) : [-0.2, 0, 0.2].map((f) => f * s.w);
    return Math.max(...xs.map((x) => topAt(g, x, -s.d / 2 + 0.03))) > Math.max(...xs.map((x) => topAt(g, x, s.d / 2 - 0.04))) + 0.08;
  },
  // The pillows (the bedding's lightest colour) lie at the head, −z, behind
  // the duvet's middle; a crib has none, and no front.
  bed: (g, s, r) => {
    if (r.params.size === "crib") return true;
    const c = centreOfColour(g, "#8c8c8c"), duvet = centreOfColour(g, "#000000");
    return c !== null && duvet !== null && c.z < 0 && c.z < duvet.z - 0.1;
  },
  table: null,
  // Stairs are climbed from the front (+z): up the first flight's middle,
  // the step at the front is lower than what is at the back (the floor above's
  // edge for a straight flight, the landing for an L or a U).
  stairs: (g, s, r) => {
    const sx = r.params.turn === "right" ? -1 : 1, f = Math.min(s.w, s.d) / 2;
    // Two or three landings: the first flight up the side, f wide (stairFlights).
    const fm = Math.min(1.1, r.params.shape === "l2" ? Math.min(s.w / 3, s.d / 2) : Math.min(s.w, s.d) / 3);
    const x = r.params.shape === "u" ? sx * s.w / 4 : r.params.shape === "l" ? sx * (s.w / 2 - f / 2)
      : r.params.shape === "l2" || r.params.shape === "l3" ? sx * (s.w / 2 - fm / 2) : 0;
    // (A rise under a metre is a step or two: never higher at the front.)
    // Three landings: the last flight passes over the first one's front, so
    // the front is looked at just behind it.
    const zf = r.params.shape === "l3" ? s.d / 2 - fm - 0.05 : s.d / 2 - 0.05;
    return topAt(g, x, zf) < topAt(g, x, -s.d / 2 + 0.05) - (s.h >= 1 ? 0.1 : -1e-3);
  },
  // A chair's back is at −z, as a sofa's; a stool has none and no front.
  chair: (g, s, r) => r.params.style === "stool" ? true
    : Math.max(...[-0.2, 0, 0.2].map((f) => topAt(g, f * s.w, -s.d / 2 + 0.02)))
      > Math.max(...[-0.2, 0, 0.2].map((f) => topAt(g, f * s.w, s.d / 2 - 0.04))) + 0.08,
  // Drawers face +z, where you sit: the pedestal shows its fronts from +z and
  // its body from −z. With no drawers, the back panel is at −z.
  desk: (g, s, r) => {
    if (r.params.drawers === "none") return !r.params.back || frontHitZ(g, 0, s.h * 0.75) < 0;
    const sx = r.params.drawers === "left" ? -1 : 1, pw = Math.min(0.42, s.w * 0.32);
    const xs = [0.2, 0.4, 0.6, 0.8].map((f) => sx * (s.w / 2 - 0.005 - pw * f)), ys = [0.1, 0.2, 0.3, 0.4].map((f) => s.h * f);
    return shows(g, xs, ys, 1, (c) => c !== "ff0000") > 0.6 && shows(g, xs, ys, -1, (c) => c === "ff0000") > 0.6;
  },
  // Fronts (drawers or doors) and handles face +z; the body is all that shows from −z.
  dresser: (g, s) => {
    const xs = [-0.37, -0.23, -0.11, 0.07, 0.19, 0.33].map((f) => f * s.w), ys = [0.33, 0.47, 0.61, 0.73, 0.87].map((f) => s.h * f);
    return shows(g, xs, ys, 1, (c) => c !== "ff0000") > 0.5 && shows(g, xs, ys, -1, (c) => c === "ff0000") > 0.9;
  },
  // The screen (its own part) is what you see of the TV from +z, and faces +z.
  tv: (g, s, r) => {
    const sc = g.userData.parts.screen, bb = new THREE.Box3().setFromObject(sc), c = bb.getCenter(new THREE.Vector3());
    const h = hitFrom(g, new THREE.Vector3(c.x, c.y, 20), new THREE.Vector3(0, 0, -1));
    const n = sc.geometry.attributes.normal, front = [...Array(n.count).keys()].some((i) => n.getZ(i) > 0.99);
    return h && h.object === sc && front;
  },
  lamp: null,
  rug: null,
  // Open toward +z: rays from the front travel in to the books or the back
  // panel; from behind they stop at once. With neither, it has no front.
  shelf: (g, s, r) => {
    const books = centreOfColour(g, "#000000");                   // the first books' colour
    if (books && books.z >= 0) return false;
    if (!r.params.back || r.params.style === "wall") return true;
    const xs = [-0.37, -0.21, -0.06, 0.09, 0.23, 0.38].map((f) => f * s.w), ys = [0.13, 0.27, 0.41, 0.56, 0.69, 0.83].map((f) => s.h * f);
    return depthBias(g, s, xs, ys) > 0.003;
  },
  // Doors (and any drawers) face +z; only the body shows from −z.
  wardrobe: (g, s) => {
    const xs = [-0.37, -0.23, -0.11, 0.07, 0.19, 0.33].map((f) => f * s.w), ys = [0.33, 0.47, 0.61, 0.73, 0.87].map((f) => s.h * f);
    return shows(g, xs, ys, 1, (c) => c !== "ff0000") > 0.5 && shows(g, xs, ys, -1, (c) => c === "ff0000") > 0.9;
  },
  plant: null,
  // A nightstand's fronts (its second colour) are in its front half; from behind only its body shows.
  nightstand: (g, s) => {
    const c = centreOfColour(g, "#000000"), xs = [-0.3, -0.1, 0.1, 0.3].map((f) => f * s.w), ys = [0.5, 0.7, 0.9].map((f) => s.h * f);
    return c !== null && c.z > 0 && shows(g, xs, ys, -1, (k) => k === "ff0000") > 0.9;
  },
  bench: null,
  ottoman: null,
  // Kitchen units (2026-11): their fronts (the first colour) face +z and only
  // the body (the second) shows from −z, looked at between the kick and the
  // worktop (a sink's worktop is lower than its box by the tap: 1.2 m of sink
  // is a 0.9 m worktop).
  base_cabinet: (g, s) => kitchenFront(g, s, 0.16, 0.9),
  sink: (g, s, r) => kitchenFront(g, s, 0.16, 0.9 * F.worktopOf(r) / s.h),
  dishwasher: (g, s) => kitchenFront(g, s, 0.16, 0.9),
  tall_cabinet: (g, s) => kitchenFront(g, s, 0.12, 0.95),
  wall_cabinet: (g, s) => kitchenFront(g, s, 0.08, 0.92),
  // A stove's oven door (its dark glass) is at the front; a fridge's pulls (its second colour).
  stove: (g, s) => centreOfColour(g, "#17191c").z > s.d / 4,
  fridge: (g, s) => centreOfColour(g, "#000000").z > s.d / 4,
  // The bathroom: a toilet's cistern (or its boxed-in frame) stands at the
  // back; a basin's, a bath's and a shower's chrome taps and riser are at the back.
  wc: (g, s) => topAt(g, 0, -s.d / 2 + 0.03) > topAt(g, 0, s.d / 2 - 0.05) + 0.05,
  basin: (g) => centreOfColour(g, "#c8ccd0").z < 0,
  bath: (g) => centreOfColour(g, "#c8ccd0").z < 0,
  shower: (g) => centreOfColour(g, "#c8ccd0").z < 0,
  // A front-loader's door (its trim) faces +z; a top-loader's controls stand at the back.
  washer: (g, s, r) => r.params.loading === "top" ? topAt(g, 0, -s.d / 2 + 0.03) > topAt(g, 0, s.d / 2 - 0.05) + 0.02
    : centreOfColour(g, "#000000").z > s.d / 4,
  dryer: (g, s) => centreOfColour(g, "#000000").z > s.d / 4,
  // The dock is at the back; the robot (or mower) waits in front of it.
  vacuum_dock: (g, s) => boundsOf(g.userData.parts.dock).getCenter(new THREE.Vector3()).z > 0 && centreOfColour(g, "#ff0000").z < 0,
  mower_dock: (g, s, r) => boundsOf(g.userData.parts.dock).min.z > -s.d / 2 + 0.05
    && (r.params.roof || topAt(g, 0, -s.d / 2 + 0.02) > topAt(g, 0, s.d / 2 - 0.02) + 0.1),
  // Headlights at the nose, +z.
  car: (g) => centreOfColour(g, "#f4f1e6").z > 0,
  // The light ring faces +z: it is the first thing a ray from the front meets there.
  charger: (g) => {
    const ring = g.userData.parts.glow[0], c = boundsOf(ring).getCenter(new THREE.Vector3());
    const h = hitFrom(g, new THREE.Vector3(c.x + 0.001, c.y + 0.001, 20), new THREE.Vector3(0, 0, -1));
    return h && h.object === ring;
  },
  radiator: null,
  // The blades are in front of the motor; a ceiling fan has no front.
  fan: (g, s, r) => r.params.style === "ceiling" || boundsOf(g.userData.parts.spin).getCenter(new THREE.Vector3()).z > 0,
  // The drivers face +z; a smart speaker is round.
  speaker: (g, s, r) => r.params.style === "smart" || boundsOf(g.userData.parts.run).getCenter(new THREE.Vector3()).z > 0,
  tag: null,
  scanner: null,
  other: null,
};
for (const kind of Object.keys(F.FURNITURE)) {
  tryCase(`front: ${kind}`, () => {
    check(`front: ${kind}`, kind in FRONT, "every kind has a front probe or is listed as having no front");
    const probe = FRONT[kind];
    if (!probe) return;
    for (const [label, recipe0] of variants(kind)) {
      const recipe = { ...recipe0, colors: ["#ff0000", "#000000", "#0000ff", "#00ff00"].slice(0, F.FURNITURE[kind].colors.length) };
      const g = F.buildPiece(THREE, recipe, { quality: "low" });
      const r = F.clampRecipe(recipe);
      check(`front: ${kind}`, probe(g, F.pieceSize(r), r), label);
      F.disposePiece(g);
    }
  });
}

// Floating stairs stand on one spine down the middle and touch no wall:
// no board anywhere (the Sides colour is never drawn), the spine (the Rail
// colour, even with no rail) is the first thing met from below under every
// flight's middle and every landing; Auto rails both sides, while treads
// only keeps its board on the wall side and its rail on the open side.
tryCase("build: floating stairs stand on a spine and touch no wall", () => {
  const SIZES = { straight: [0.95, 3.6], l: [2.0, 3.0], u: [2.0, 2.9], l2: [2.8, 3.0], l3: [3.0, 3.0] };
  const base = F.defaultRecipe("stairs"), col = ["#ff0000", "#000000", "#0000ff"];
  const recipeOf = (params) => ({ ...base, width_m: SIZES[params.shape][0], depth_m: SIZES[params.shape][1], height_m: 2.8,
    colors: col, params: { ...base.params, ...params } });
  const fromBelow = (g, x, z) => { const h = hitFrom(g, new THREE.Vector3(x, -1, z), new THREE.Vector3(0, 1, 0)); return h ? h.object.material.color.getHexString() : null; };
  for (const shape of F.STAIR_SHAPES) for (const turn of ["left", "right"]) for (const quality of ["low", "high"]) {
    const params = { shape, turn, style: "floating", rail: "none" }, recipe = recipeOf(params), where = `${shape} ${turn} ${quality}`;
    const g = F.buildPiece(THREE, recipe, { quality }), s = F.pieceSize(F.clampRecipe(recipe));
    check("build: floating stairs stand on a spine and touch no wall", centreOfColour(g, "#000000") === null, { where, boards: true });
    check("build: floating stairs stand on a spine and touch no wall", centreOfColour(g, "#0000ff") !== null, { where, spine: false });
    const L0 = F.stairFlights({ w: s.w, d: s.d, h: s.h }, F.clampRecipe(recipe).params);
    const spots = [...L0.flights.map((Fl) => [Fl.s[0] + Fl.d[0] * Fl.L / 2, Fl.s[1] + Fl.d[1] * Fl.L / 2]),
      ...L0.landings.map((Lg) => [(Lg.x0 + Lg.x1) / 2, (Lg.z0 + Lg.z1) / 2])];
    for (const [x, z] of spots) check("build: floating stairs stand on a spine and touch no wall", fromBelow(g, x, z) === "0000ff", { where, x, z, hit: fromBelow(g, x, z) });
    F.disposePiece(g);
  }
  const S = { w: 2, d: 3, h: 2.8 }, n = (p) => F.stairFlights(S, p).rails.length;
  check("build: floating stairs stand on a spine and touch no wall", n({ shape: "l", style: "floating" }) === n({ shape: "l", style: "floating", rail: "both" }), "auto rails both sides");
  check("build: floating stairs stand on a spine and touch no wall", n({ shape: "l", style: "treads" }) < n({ shape: "l", style: "treads", rail: "both" }), "treads only: auto on the open side");
  const g = F.buildPiece(THREE, recipeOf({ shape: "straight", style: "treads", rail: "none" }), { quality: "low" });
  check("build: floating stairs stand on a spine and touch no wall", centreOfColour(g, "#000000") !== null, "treads only keeps its wall board");
  F.disposePiece(g);
});

// Floating stairs from above and below, every shape, rises down to a few
// steps: nothing of the spine's metal shows on top of a tread (a hanger
// through it, a landing's beam over the last one), and under every tread,
// something holds it within 0.12 m (the spine, a bracket, a post, a beam).
tryCase("build: floating stairs, every tread held from below, nothing through it", () => {
  const SIZES = { straight: [0.95, 3.6], l: [2.0, 3.0], u: [2.0, 2.9], l2: [2.8, 3.0], l3: [3.0, 3.0] };
  const base = F.defaultRecipe("stairs"), col = ["#ff0000", "#000000", "#0000ff"], DOWN = new THREE.Vector3(0, -1, 0);
  for (const shape of F.STAIR_SHAPES) for (const rise of [0.3, 0.55, 0.8, 1.0, 1.6, 2.8]) for (const quality of ["low", "high"]) {
    const recipe = { ...base, width_m: SIZES[shape][0], depth_m: SIZES[shape][1], height_m: rise, colors: col,
                     params: { ...base.params, shape, style: "floating", rail: "none" } };
    const g = F.buildPiece(THREE, recipe, { quality }), s = F.pieceSize(F.clampRecipe(recipe));
    const L0 = F.stairFlights({ w: s.w, d: s.d, h: s.h }, F.clampRecipe(recipe).params), T = Math.min(0.045, L0.riser * 0.35);
    const where = `${shape} rise ${rise} ${quality}`;
    for (const st of L0.steps) {
      const cx = (st.x0 + st.x1) / 2, cz = (st.z0 + st.z1) / 2;
      for (const f of [0.1, 0.5, 0.9]) {
        const x = st.ax === "x" ? st.x0 + (st.x1 - st.x0) * f : cx, z = st.ax === "z" ? st.z0 + (st.z1 - st.z0) * f : cz;
        const top = hitFrom(g, new THREE.Vector3(x, st.h + 6, z), DOWN);
        const c = top ? top.object.material.color.getHexString() : null;
        check("build: floating stairs, every tread held from below, nothing through it", c === "ff0000", { where, x, z, h: st.h, top: c, y: top && top.point.y });
      }
      // From inside the tread down (a bracket or post reaches into it): how far below its underside the first thing is.
      const y = st.h - T / 2, under = hitFrom(g, new THREE.Vector3(cx, y, cz), DOWN), gap = Math.max(0, (st.h - T) - (under ? under.point.y : 0));
      check("build: floating stairs, every tread held from below, nothing through it", gap <= 0.12, { where, cx, cz, h: st.h, gap });
    }
    F.disposePiece(g);
  }
});

// Stairs are drawn at the width they are kept at (up to the 3D file's 8 m),
// the width the floor above is cut at (live_aboard_storey.js footprint): an
// L round a hall 4.09 m wide is drawn 4.09 m wide, not 4.
tryCase("build: stairs are drawn as wide as they are kept, as wide as their opening", () => {
  const base = F.defaultRecipe("stairs");
  for (const [shape, w] of [["l2", 4.09], ["u", 5.5], ["straight", 8]]) {
    const r = { ...base, width_m: w, depth_m: 3.0, height_m: 2.8, params: { ...base.params, shape } };
    const g = F.buildPiece(THREE, r, { quality: "low" }), bb = boundsOf(g);
    check("build: stairs are drawn as wide as they are kept, as wide as their opening",
      Math.abs(F.pieceSize(F.clampRecipe(r)).w - w) < 1e-9 && bb.max.x - bb.min.x > w - 0.1 && bb.max.x - bb.min.x <= w + EPS,
      { shape, w, size: F.pieceSize(F.clampRecipe(r)), x: [bb.min.x, bb.max.x] });
    F.disposePiece(g);
  }
});

// ── unknown ─────────────────────────────────────────────────────────────────
tryCase("unknown: an unknown kind is a box of its size", () => {
  for (const q of ["low", "high"]) {
    const r = { kind: "grand piano", params: { keys: 88 }, colors: ["#101010"], width_m: 1.5, depth_m: 1.9, height_m: 1.0 };
    const g = F.buildPiece(THREE, r, { quality: q }), bb = boundsOf(g);
    const size = bb.getSize(new THREE.Vector3());
    const c = F.clampRecipe(r);
    check("unknown: an unknown kind is a box of its size", c.kind === "grand piano" && c.params.keys === 88
      && Math.abs(size.x - 1.5) < EPS && Math.abs(size.z - 1.9) < EPS && Math.abs(size.y - 1.0) < EPS && Math.abs(bb.min.y) < EPS
      && meshesOf(g).length === 1 && sameColour(meshesOf(g)[0], "#101010") && g.userData.fallback === true, { q, size });
    F.disposePiece(g);
  }
});

// ── dispose ─────────────────────────────────────────────────────────────────
function spy(objs){ const fired = new Set(); for (const o of objs) o.addEventListener("dispose", () => fired.add(o)); return fired; }
function resOf(g){
  const geos = new Set(), mats = new Set();
  g.traverse((o) => { if (o.geometry) geos.add(o.geometry); if (o.material) mats.add(o.material); });
  return { geos: [...geos], mats: [...mats], texs: [...mats].map((m) => m.map).filter(Boolean) };
}
tryCase("dispose: a piece frees what it made, never what another uses", () => {
  for (const quality of ["low", "high"]) {
    const a = F.buildPiece(THREE, F.defaultRecipe("sofa"), { quality });
    const b = F.buildPiece(THREE, F.defaultRecipe("sofa"), { quality });
    const ra = resOf(a), rb = resOf(b);
    const shared = ra.mats.filter((m) => rb.mats.includes(m));
    check("dispose: a piece frees what it made, never what another uses", shared.length === ra.mats.length && shared.length > 0
      && ra.geos.every((x) => !rb.geos.includes(x)), { quality, shared: shared.length, mats: ra.mats.length });
    const fired = spy([...ra.geos, ...ra.mats, ...ra.texs, ...rb.geos]);
    F.disposePiece(a);
    F.disposePiece(a);                                   // twice is harmless
    check("dispose: a piece frees what it made, never what another uses",
      ra.geos.every((x) => fired.has(x)) && ra.mats.every((m) => !fired.has(m)) && ra.texs.every((t) => !fired.has(t))
      && rb.geos.every((x) => !fired.has(x)), { quality, step: "first" });
    F.disposePiece(b);
    check("dispose: a piece frees what it made, never what another uses",
      ra.mats.every((m) => fired.has(m)) && ra.texs.every((t) => fired.has(t)) && (quality === "low" || ra.texs.length > 0),
      { quality, step: "last", texs: ra.texs.length });
    const c = F.buildPiece(THREE, F.defaultRecipe("sofa"), { quality });
    check("dispose: a piece frees what it made, never what another uses", resOf(c).mats.every((m) => !ra.mats.includes(m)), "a freed look is made afresh");
    F.disposePiece(c);
  }
});
tryCase("dispose: a live part's own material goes with its piece", () => {
  let tried = 0;
  for (const [kind, def] of Object.entries(F.FURNITURE)) {
    if (!["glow", "screen", "warm", "charge"].includes(def.live)) continue;     // parts that only move share their looks
    tried++;
    const g = F.buildPiece(THREE, F.defaultRecipe(kind), { quality: "high" });
    const own = resOf(g).mats.filter((m) => m.userData.ownPart);
    const fired = spy(own);
    F.disposePiece(g);
    check("dispose: a live part's own material goes with its piece", own.length > 0 && own.every((m) => fired.has(m)), kind);
  }
  check("dispose: a live part's own material goes with its piece", true, tried);
});

// ── figure ──────────────────────────────────────────────────────────────────
tryCase("figure: FIGURE is well-formed", () => {
  const P = F.FIGURE;
  const h = P.params.find((s) => s.key === "height_m");
  check("figure: FIGURE is well-formed", P.params.every(paramOk) && h && h.min === 1 && h.max === 2.1
    && ["build", "hair"].every((k) => P.params.some((s) => s.key === k))
    && JSON.stringify(P.params.find((s) => s.key === "build").choices) === JSON.stringify(["slim", "medium", "broad"])
    && JSON.stringify(P.params.find((s) => s.key === "hair").choices) === JSON.stringify(["none", "short", "long", "bun", "ponytail", "curly"])
    && ["hair", "skin", "top", "bottom"].every((k) => /^#[0-9a-f]{6}$/.test(P.colors[k]) && typeof P.colorNames[k] === "string"), P);
  // The body (2026-12-12): simple unless a figure says lifelike, so one saved before has no word and stays the token; a
  // new one starts lifelike (fresh). Clothes, a beard and the shoes are the lifelike body's alone.
  const style = P.params.find((s) => s.key === "style");
  check("figure: FIGURE is well-formed", style && style.def === "simple" && style.fresh === "lifelike" && style.ai === false
    && JSON.stringify(style.choices) === JSON.stringify(["simple", "lifelike"])
    && ["beard", "top", "bottom"].every((k) => P.params.find((s) => s.key === k).only === "lifelike")
    && P.params.find((s) => s.key === "beard").ai === false && P.colorOnly.shoes === "lifelike" && P.colorOnly.eyes === "lifelike"
    && JSON.stringify(P.colorNoAi) === JSON.stringify(["eyes"]) && /^#[0-9a-f]{6}$/.test(P.colors.eyes)
    && /^#[0-9a-f]{6}$/.test(P.colors.shoes) && typeof P.colorNames.shoes === "string", P);
});
// A child is not a shrunk adult: the head is a bigger share of the height.
tryCase("figure: a child's head is bigger for its height", () => {
  const headOf = (h) => {
    const g = F.buildFigure(THREE, { height_m: h, hair: "none" }, { quality: "low" });
    g.updateMatrixWorld(true);
    const eyes = centreOfColour(g, "#1d1d1f"), top = boundsOf(g).max.y;
    F.disposePiece(g);
    return (top - eyes.y) / h;
  };
  check("figure: a child's head is bigger for its height", headOf(1.0) > headOf(1.75) * 1.15, { kid: headOf(1.0), adult: headOf(1.75) });
});
tryCase("figure: across its range", () => {
  const P = F.FIGURE, base = {};
  for (const s of P.params) base[s.key] = s.def;
  const vs = [["default", base], ["garbage", { height_m: "tall", build: "huge", hair: 3, colors: { hair: "nope" } }], ["nothing", null]];
  for (const s of P.params) {
    const vals = s.type === "choice" ? s.choices : s.type === "bool" ? [false, true] : [s.min, (s.min + s.max) / 2, s.max];
    for (const v of vals) vs.push([`${s.key}=${v}`, { ...base, [s.key]: v }]);
  }
  for (const height_m of [1, 2.1]) for (const hat of [false, true]) for (const hair of ["long", "bun"]) vs.push([`${height_m} ${hat} ${hair}`, { ...base, height_m, hat, hair, glasses: true }]);
  // Every one of them as both bodies; the lifelike one in each pair of clothes too.
  const all = [];
  for (const [label, params] of vs) for (const style of ["simple", "lifelike"]) all.push([`${style} ${label}`, params && typeof params === "object" ? { ...params, style } : params, style]);
  for (const top of P.params.find((s) => s.key === "top").choices) for (const bottom of P.params.find((s) => s.key === "bottom").choices) {
    for (const height_m of [1, 2.1]) all.push([`lifelike ${top} ${bottom} ${height_m}`, { ...base, style: "lifelike", top, bottom, height_m, beard: true, build: "broad" }, "lifelike"]);
  }
  const headY = (g) => { g.updateMatrixWorld(true); return g.userData.parts.joints.head.getWorldPosition(new THREE.Vector3()).y; };
  for (const [label, params, style] of all) {
    for (const quality of ["low", "high"]) {
      const g = F.buildFigure(THREE, params, { quality });
      const lifelike0 = style === "lifelike" && params && typeof params === "object";
      const H = Number.isFinite(+(params && params.height_m)) && params && typeof params.height_m === "number" ? params.height_m : 1.75;
      const bb = boundsOf(g), tris = trianglesOf(g), inw = inwardFaces(g);
      const eyes = centreOfColour(g, "#1d1d1f");
      check("figure: across its range", Math.abs(bb.min.y) < EPS && bb.max.y <= H + EPS && bb.max.y >= H * 0.95
        && Math.abs(bb.max.x + bb.min.x) < 0.01 && bb.max.x - bb.min.x <= g.userData.size.w + EPS && bb.max.z - bb.min.z <= g.userData.size.d + EPS
        // A simple figure's eyes are two dark dots on its front; a lifelike one's are painted on its face, so its head
        // (a part of its own) is what is looked for, up where a head is.
        && (lifelike0 ? headY(g) > H * 0.78 && headY(g) < H * 0.93 : eyes && eyes.z > 0 && eyes.y > H * 0.85), { label, quality, min: bb.min, max: bb.max, H });
      // A lifelike figure is skinned over sections, its head sculpted: more triangles than a piece of furniture, for the
      // few people a house has (FIGURE_BUDGET).
      check("figure: across its range", tris <= (lifelike0 ? FIGURE_BUDGET : BUDGET)[quality] && inw.bad === 0, { label, quality, tris, inw });
      // A simple figure has no part that moves; a lifelike one its joints (a null or garbage figure is the simple one).
      const J = g.userData.parts.joints, lifelike = style === "lifelike" && params && typeof params === "object";
      check("figure: across its range", g.userData.kind === "figure" && (lifelike
        ? !!J && J.legs.length === 2 && J.arms.length === 2 && J.legs.every((q) => q.hip && q.knee && q.ankle) && !!J.spine && !!J.head
          && J.stride > 0.4 * H && J.stride < 1.1 * H && F.figureStride(g) === J.stride
        : Object.keys(g.userData.parts).length === 0 && F.figureStride(g) === 0 && F.poseFigure(g, 1, 1) === false), label);
      stats.figure = { low: Math.max(stats.figure?.low || 0, quality === "low" ? tris : 0), high: Math.max(stats.figure?.high || 0, quality === "high" ? tris : 0) };
      F.disposePiece(g);
    }
  }
});

// A lifelike figure walks (poseFigure): standing, its feet are on the floor under it; in full stride one foot is ahead
// and one behind by about a step, neither foot goes under the floor nor leaves it by more than a lifted step, the
// arms swing against the legs, and standing again it is exactly as it was built.
tryCase("figure: a lifelike one walks on its legs", () => {
  for (const bottom of ["trousers", "skirt"]) for (const H of [1.1, 1.75, 2.05]) {
    const g = F.buildFigure(THREE, { style: "lifelike", height_m: H, bottom }, { quality: "low" });
    const J = g.userData.parts.joints;
    // A lower leg with its foot, as a box in the house: its lowest point is the sole.
    const sole = (L) => { g.updateMatrixWorld(true); return new THREE.Box3().setFromObject(L.knee); };
    const still = J.legs.map((L) => sole(L));
    check("figure: a lifelike one walks on its legs", still.every((b) => Math.abs(b.min.y) < EPS) && F.poseFigure(g, 0, 0) === true, { H, bottom, y: still.map((b) => b.min.y) });
    let lo = Infinity, hi = -Infinity, spread = 0;
    for (let i = 0; i < 32; i++) {
      F.poseFigure(g, i * Math.PI / 16, 1);
      const bs = J.legs.map((L) => sole(L));
      lo = Math.min(lo, ...bs.map((b) => b.min.y)); hi = Math.max(hi, Math.min(...bs.map((b) => b.min.y)));
      spread = Math.max(spread, Math.abs((bs[0].min.z + bs[0].max.z) / 2 - (bs[1].min.z + bs[1].max.z) / 2));
    }
    // The lower foot stays within a few centimetres of the floor all the way round; the feet part by about a step.
    check("figure: a lifelike one walks on its legs", lo > -0.05 * H && hi < 0.05 * H && spread > 0.15 * H && spread < 0.6 * H
      && Math.abs(spread - J.stride / 2) < 0.12 * H, { H, bottom, lo, hi, spread, stride: J.stride });
    // Just after a foot is put down ahead: that leg is forward, the other behind, and each arm against its leg.
    F.poseFigure(g, 0.3, 1);
    const sw = J.arms.map((A) => A.shoulder.rotation.x - 0.03), fz = J.legs.map((L) => { const b = sole(L); return (b.min.z + b.max.z) / 2; });
    const lead = fz[0] > fz[1] ? 0 : 1;                     // the leg ahead: the arm on its side is back (turned to +x)
    check("figure: a lifelike one walks on its legs", sw[0] * sw[1] < 0 && Math.abs(fz[0] - fz[1]) > 0.1 * H && sw[lead] > 0 && J.arms[lead].s === J.legs[lead].s, { sw, fz });
    F.poseFigure(g, 2.2, 0);
    const again = J.legs.map((L) => sole(L));
    check("figure: a lifelike one walks on its legs", again.every((b, i) => Math.abs(b.min.y - still[i].min.y) < 1e-9 && Math.abs(b.max.z - still[i].max.z) < 1e-9), { H, bottom });
    F.disposePiece(g);
  }
});

// ── sectional sofas (2026-11-30) ─────────────────────────────────────────────
// A sofa saved before sectionals (no sectional, run_d_m or return_w_m) is
// drawn exactly as it was: these are the digests of what 0.38.308's builder
// drew for them (every vertex, colour and placement), at Low and High.
const geoDigest = (g) => {
  const h = createHash("sha256");
  g.updateMatrixWorld(true);
  g.traverse((o) => {
    if (!o.isMesh) return;
    h.update(o.material.color.getHexString() + "|");
    h.update(Array.from(o.matrixWorld.elements, (v) => v.toFixed(5)).join(",") + "|");
    h.update(Array.from(o.geometry.attributes.position.array, (v) => (Math.round(v * 1e5) / 1e5).toFixed(5)).join(",") + ";");
  });
  return h.digest("hex").slice(0, 16);
};
tryCase("sectional: a sofa saved before sectionals is drawn exactly as it was", () => {
  const name = "sectional: a sofa saved before sectionals is drawn exactly as it was";
  const OLD = [
    [{ kind: "sofa" }, "cff55f0a3f1dcb01", "e7209622b12ab049"],
    [{ kind: "sofa", params: { seats: 4, arms: "wide", cushions: 4 }, colors: ["#58616e", "#d9cdb8"] }, "59b4e0139db66eec", "80694340551fe664"],
    [{ kind: "sofa", params: { seats: 2, arms: "rolled", legs: "metal", cushions: 2, seat_h_m: 0.4 }, width_m: 1.6, depth_m: 0.95, height_m: 0.8 },
     "5f3cf38b524189a0", "dce9422606fb6dcb"],
    [{ kind: "sofa", params: { seats: 1, arms: "none", legs: "none", cushions: 0 }, width_m: 0.9, depth_m: 0.7, height_m: 0.7 }, "1be27c8ac228ed73", "e1e22dd69f5ed330"],
    [{ kind: "sofa", params: { seats: 3, arms: "slim", legs: "block" }, width_m: 3.6, depth_m: 1.2, height_m: 1.1 }, "221de25cd2bb2bb3", "7a064a56b2874a0a"],
    // An armchair is drawn by the sofa's builder.
    [{ kind: "chair", params: { style: "armchair", arms: true }, width_m: 0.85, depth_m: 0.85, height_m: 0.85 }, "a3f54806eb7432f8", "0efb8c87ce86c9e8"],
  ];
  for (const [r, low, high] of OLD) {
    const got = ["low", "high"].map((quality) => { const g = F.buildPiece(THREE, r, { quality }); const d = geoDigest(g); F.disposePiece(g); return d; });
    check(name, got[0] === low && got[1] === high, { r, got, want: [low, high] });
    // Read, it keeps every number it had and is straight; its footprint is a rectangle's four corners.
    const c = F.clampRecipe(r);
    check(name, c.kind !== "sofa" || (c.params.sectional === "straight" && F.sectionalOf(c.params, c.width_m, c.depth_m) === null
      && Object.entries(r.params || {}).every(([k, v]) => c.params[k] === v) && ["width_m", "depth_m", "height_m"].every((k) => !(k in r) || c[k] === r[k])), c);
    const pc = { recipe: r, x_m: 3, y_m: 4, rotation: 30 };
    check(name, JSON.stringify(P.outlineOf(pc)) === JSON.stringify(P.cornersOf(P.boxOf(pc))) && P.outlineOf(pc).length === 4, P.outlineOf(pc));
  }
});
// Its shape: L with the return on the left (−x, the side live_aboard_pieces.js
// calls left) or the right, U with both; Width × Depth is the whole footprint.
// From above, the corner the L leaves empty is empty and each return and the
// run are there, and the footprint (outlineOf) is the drawing's: a point well
// inside it has sofa over it, a point well outside has none.
tryCase("sectional: L left, L right and U are drawn where their footprint is", () => {
  const name = "sectional: L left, L right and U are drawn where their footprint is";
  const W = 2.8, D = 1.8, rd = 0.9, rw = 0.9;
  const want = { l_left: 6, l_right: 6, u: 8 };
  for (const sectional of ["l_left", "l_right", "u"]) for (const quality of ["low", "high"]) {
    const r = { kind: "sofa", params: { sectional, run_d_m: rd, return_w_m: rw, arms: "slim" }, width_m: W, depth_m: D, height_m: 0.82, colors: ["#ff0000", "#000000"] };
    const g = F.buildPiece(THREE, r, { quality }), sec = F.sectionalOf(F.clampRecipe(r).params, W, D);
    const left = sec && sec.sides.includes(-1), right = sec && sec.sides.includes(1);
    const has = (x, z) => topAt(g, x, z) > 0.05;
    check(name, sec && JSON.stringify(sec.sides) === JSON.stringify({ l_left: [-1], l_right: [1], u: [-1, 1] }[sectional]), { sectional, sec });
    // The run along the back, across the whole width.
    check(name, [-1.2, 0, 1.2].every((x) => has(x, -D / 2 + 0.3)), { sectional, quality, run: false });
    // In front of the run: a return on each side it has one, nothing on a side it has none, nothing in the middle.
    const zf = D / 2 - 0.2;
    check(name, has(-W / 2 + 0.3, zf) === left && has(W / 2 - 0.3, zf) === right && !has(0, zf), { sectional, quality, left, right });
    // Its footprint, in its own frame at rotation 0 (across = +x, front = +z).
    const pts = P.outlineOf({ recipe: r, x_m: 0, y_m: 0, rotation: 0 });
    check(name, pts.length === want[sectional], { sectional, pts });
    const inPoly = (x, y) => { let c = false; for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const [xi, yi] = pts[i], [xj, yj] = pts[j]; if ((yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi) c = !c; } return c; };
    const edge = (x, y) => pts.some((a, i) => { const b = pts[(i + 1) % pts.length], dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
      const t = Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / L2)); return Math.hypot(x - a[0] - dx * t, y - a[1] - dy * t) < 0.12; });
    const bad = [];
    for (let x = -W / 2 + 0.05; x < W / 2; x += 0.1) for (let z = -D / 2 + 0.05; z < D / 2; z += 0.1) {
      if (edge(x, z)) continue;
      if (inPoly(x, z) !== has(x, z)) bad.push([+x.toFixed(2), +z.toFixed(2), inPoly(x, z)]);
    }
    check(name, bad.length === 0, { sectional, quality, bad: bad.slice(0, 6), n: bad.length });
    F.disposePiece(g);
  }
});
// The builder's rule and the footprint's are one: across sizes and settings,
// outlineOf has 6 corners exactly when sectionalOf says L, 8 when U, else 4.
tryCase("sectional: outlineOf follows sectionalOf", () => {
  const name = "sectional: outlineOf follows sectionalOf", bad = [];
  for (const sectional of ["straight", "l_left", "l_right", "u", "nonsense", undefined]) for (const W of [0.6, 1.2, 1.4, 2.1, 5]) for (const D of [0.6, 0.85, 0.9, 1.1, 3])
    for (const [rd, rw] of [[0.6, 0.6], [0.9, 0.9], [1.2, 0.6], [undefined, "0.7"], ["x", null]]) {
      const r = F.clampRecipe({ kind: "sofa", params: { sectional, run_d_m: rd, return_w_m: rw }, width_m: W, depth_m: D });
      const sec = F.sectionalOf(r.params, r.width_m, r.depth_m), n = P.outlineOf({ recipe: { kind: "sofa", params: { sectional, run_d_m: rd, return_w_m: rw }, width_m: W, depth_m: D } }).length;
      const want = !sec ? 4 : sec.sides.length === 2 ? 8 : 6;
      if (n !== want) bad.push({ sectional, W, D, rd, rw, n, want });
    }
  check(name, bad.length === 0, bad.slice(0, 5));
});
// The base cabinet can be a whole counter run or an island: 7 m × 1.6 m is kept and drawn that size.
tryCase("build: a base cabinet 7 m long and 1.6 m deep is kept and drawn at that size", () => {
  const name = "build: a base cabinet 7 m long and 1.6 m deep is kept and drawn at that size";
  const r = F.clampRecipe({ kind: "base_cabinet", width_m: 7, depth_m: 1.6, height_m: 0.9 });
  check(name, r.width_m === 7 && r.depth_m === 1.6 && F.FURNITURE.base_cabinet.size.width_m[2] === 0.6 && F.FURNITURE.base_cabinet.size.depth_m[2] === 0.62, r);
  for (const quality of ["low", "high"]) {
    const g = F.buildPiece(THREE, r, { quality }), bb = boundsOf(g);
    check(name, Math.abs(bb.max.x - bb.min.x - 7) < 0.01 && Math.abs(bb.max.z - bb.min.z - 1.6) < 0.01 && trianglesOf(g) <= BUDGET[quality], { quality, min: bb.min, max: bb.max });
    F.disposePiece(g);
  }
});
// Nightstand, bench and ottoman: kinds of their own in the Build menu, each with its own builder (no box).
tryCase("build: nightstand, bench and ottoman are kinds of their own", () => {
  const name = "build: nightstand, bench and ottoman are kinds of their own";
  const want = { nightstand: ["storage", [0.45, 0.4, 0.55]], bench: ["seating", [1.2, 0.4, 0.45]], ottoman: ["seating", [0.6, 0.6, 0.42]] };
  for (const [kind, [cat, size]] of Object.entries(want)) {
    const def = F.FURNITURE[kind], r = F.defaultRecipe(kind);
    check(name, def && def.group === "furniture" && def.category === cat && F.FURNITURE_KINDS.includes(kind)
      && JSON.stringify([r.width_m, r.depth_m, r.height_m]) === JSON.stringify(size), { kind, def: def && def.category });
    const g = F.buildPiece(THREE, r, { quality: "low" });
    check(name, g.userData.fallback === false && meshesOf(g).length > 0, kind);
    F.disposePiece(g);
  }
});

// The starter set (Furnish's ready-made pieces): each recipe is exactly what
// clampRecipe keeps, and builds inside its own box at Low and High.
tryCase("starters: every starter recipe is kept as it is and builds inside its box", () => {
  const bad = [];
  for (const st of F.STARTER_SET || []) {
    if (JSON.stringify(F.clampRecipe(st.recipe)) !== JSON.stringify(st.recipe)) { bad.push([st.name, "changed by clampRecipe"]); continue; }
    for (const quality of ["low", "high"]) {
      const g = F.buildPiece(THREE, st.recipe, { quality }), bb = boundsOf(g), r = st.recipe, e = 1e-3;
      if (bb.isEmpty() || bb.max.x - bb.min.x > r.width_m + e || bb.max.z - bb.min.z > r.depth_m + e || bb.max.y - bb.min.y > r.height_m + e)
        bad.push([st.name, quality, bb.min.toArray(), bb.max.toArray()]);
      F.disposePiece(g);
    }
  }
  check("starters: every starter recipe is kept as it is and builds inside its box",
    (F.STARTER_SET || []).length >= 10 && bad.length === 0, bad);
});

// A sink's and a basin's box goes up to the top of its tap (2026-11-18):
// worktopOf, what a window's sill is measured against, is the worktop (the
// rim) as drawn: the top of all but the chrome tap, which rises above it to
// the box's top. No other kind has one.
tryCase("build: a sink's worktop and a basin's rim are where worktopOf says, the tap above them inside the box; no other kind has one", () => {
  const name = "build: a sink's worktop and a basin's rim are where worktopOf says, the tap above them inside the box; no other kind has one";
  const topOf = (g, keep) => {
    g.updateMatrixWorld(true);
    const b = new THREE.Box3();
    for (const m of meshesOf(g)) if (keep(m)) b.expandByObject(m);
    return b.isEmpty() ? null : b.max.y;
  };
  const chrome = (m) => sameColour(m, "#c8ccd0"), bad = [];
  let n = 0;
  for (const kind of ["sink", "basin"]) for (const [label, recipe] of variants(kind)) {
    const r = F.clampRecipe(recipe), w = F.worktopOf(r), g = F.buildPiece(THREE, r, { quality: "low" });
    const under = topOf(g, (m) => !chrome(m)), tap = topOf(g, chrome);
    if (!(typeof w === "number" && Math.abs(under - w) <= 0.003 && tap > w + 0.03 && tap <= r.height_m + EPS)) bad.push({ kind, label, w, under, tap, h: r.height_m });
    F.disposePiece(g);
    n++;
  }
  const others = Object.keys(F.FURNITURE).filter((k) => k !== "sink" && k !== "basin" && F.worktopOf(F.defaultRecipe(k)) !== null);
  check(name, n > 40 && bad.length === 0 && others.length === 0 && Math.abs(F.worktopOf(F.defaultRecipe("sink")) - 0.9) < 1e-9, { n, bad: bad.slice(0, 4), others });
});

// Rails (2026-11-02): a new stair has none until one is chosen; auto, and a
// stair with no rail word, draw exactly as before; the three rail styles draw
// what they say.
tryCase("build: a new stair has no rail until chosen, auto draws as before, and the rail styles draw what they say", () => {
  const name = "build: a new stair has no rail until chosen, auto draws as before, and the rail styles draw what they say";
  const S = { w: 2, d: 3, h: 2.8 }, L = (p) => F.stairFlights(S, p);
  const def = F.defaultRecipe("stairs").params;
  check(name, def.rail === "none" && def.rail_style === "balustrade", { def });
  for (const shape of F.STAIR_SHAPES) for (const style of F.STAIR_STYLES) {
    const L0 = L({ shape, style, rail: "none" });
    check(name, L0.rails.length === 0 && L0.balusters.length === 0, { shape, style, rails: L0.rails.length, bal: L0.balusters.length });
  }
  // Auto, and no rail word at all: the plain rods a closed straight flight always had, both sides.
  const auto = L({ shape: "straight", style: "closed", rail: "auto" }), bare = L({ shape: "straight", style: "closed" });
  check(name, auto.plain && auto.rails.length === 2 && auto.balusters.length === 0 && JSON.stringify(bare) === JSON.stringify(auto), { auto: [auto.rails.length, auto.balusters.length] });
  const autoOpen = L({ shape: "l", style: "open", rail: "auto" });
  check(name, !autoOpen.plain && autoOpen.rails.length > 0 && autoOpen.balusters.length > 0, "auto on an open L: a balustrade on the well side, as before");
  // An edit makes a missing or nonsense rail word none (the server stamps a file's auto before it gets here) and keeps a newer rail_style word.
  const kept = F.clampRecipe({ kind: "stairs", params: { shape: "l" } }).params, junk = F.clampRecipe({ kind: "stairs", params: { rail: "Glass!", rail_style: "Rope!" } }).params;
  const newer = F.clampRecipe({ kind: "stairs", params: { rail: "both", rail_style: "rope" } }).params;
  check(name, kept.rail === "none" && kept.rail_style === "balustrade" && junk.rail === "none" && junk.rail_style === "balustrade" && newer.rail_style === "rope"
    && L(newer).look === "balustrade", { kept, junk, newer });
  // What the server stamps auto with draws exactly what auto drew (house3d_store.stamp_stair_rail).
  const same = (a, b) => { const A = L(a), B = L(b); delete A.look; delete B.look; return JSON.stringify(A) === JSON.stringify(B); };   // the same steps, rails and posts
  check(name, same({ shape: "straight", style: "closed", rail: "auto" }, { shape: "straight", style: "closed", rail: "both", rail_style: "single_bar" })
    && same({ shape: "u", style: "closed", rail: "auto" }, { shape: "u", style: "closed", rail: "outer", rail_style: "single_bar" })
    && same({ shape: "l", style: "open", rail: "auto" }, { shape: "l", style: "open", rail: "inner", rail_style: "balustrade" })
    && same({ shape: "l2", style: "closed", rail: "auto" }, { shape: "l2", style: "closed", rail: "inner", rail_style: "balustrade" })
    && same({ shape: "l", style: "floating", rail: "auto" }, { shape: "l", style: "floating", rail: "both", rail_style: "balustrade" })
    && same({ shape: "straight", style: "treads", rail: "auto" }, { shape: "straight", style: "treads", rail: "both", rail_style: "balustrade" }), "the stamp draws as auto did");
  // The styles.
  const base = { shape: "l", style: "open", rail: "both" };
  const bal = L(base), top = L({ ...base, rail_style: "topless" }), bar = L({ ...base, rail_style: "single_bar" });
  check(name, bal.look === "balustrade" && bal.rails.length > 0 && bal.balusters.length > 0 && !bal.plain, { bal: [bal.rails.length, bal.balusters.length] });
  check(name, top.look === "topless" && top.rails.length === 0 && top.balusters.length === bal.balusters.length && !top.plain, { top: [top.rails.length, top.balusters.length] });
  check(name, bar.look === "single_bar" && bar.rails.length > 0 && bar.balusters.length === 0 && bar.plain, { bar: [bar.rails.length, bar.balusters.length] });
  check(name, L({ shape: "straight", rail: "inner" }).rails.length === 1 && L({ shape: "straight", rail: "both" }).rails.length === 2, "sides");
  for (const rail_style of F.STAIR_RAIL_STYLES) for (const quality of ["low", "high"]) {
    const g = F.buildPiece(THREE, { kind: "stairs", params: { ...base, rail_style }, colors: [], width_m: 2, depth_m: 3, height_m: 2.8 }, { quality });
    check(name, g && g.isGroup && g.children.length > 0, { rail_style, quality });
    F.disposePiece(g);
  }
});

// Every top rail ends in a post that reaches it: a landing's rail ran on
// from no post, a riser above the flight's, a loose end in the air (the
// rail check, 2026-11-07). The single bar has its own rod at each end.
tryCase("build: every stair rail ends in a post that reaches it, at a landing too", () => {
  const name = "build: every stair rail ends in a post that reaches it, at a landing too", bad = [];
  for (const shape of F.STAIR_SHAPES) for (const style of F.STAIR_STYLES) for (const rail of ["both", "inner", "outer", "auto"])
    for (const turn of ["left", "right"]) for (const S of [{ w: 2.6, d: 2.4, h: 2.8 }, { w: 1, d: 3, h: 2.8 }, { w: 4.09, d: 1.91, h: 2.3 }]) {
      const L0 = F.stairFlights(S, { shape, style, rail, turn, rail_style: "balustrade" });
      if (L0.plain) continue;
      const posts = L0.balusters.filter(b => b[2] >= 0.03);
      for (const [a, b] of L0.rails) for (const q of [a, b]) {
        const ok = posts.some(([p0, p1, rad]) => Math.abs(p0[0] - q[0]) <= rad + 1e-6 && Math.abs(p0[2] - q[2]) <= rad + 1e-6 && q[1] >= p0[1] - 1e-6 && q[1] <= p1[1] + 1e-6);
        if (!ok) bad.push({ shape, style, rail, turn, S, q: q.map(v => +v.toFixed(3)) });
      }
    }
  check(name, bad.length === 0, { n: bad.length, first: bad.slice(0, 4) });
});

console.log(JSON.stringify({ cases, failures, stats }));
