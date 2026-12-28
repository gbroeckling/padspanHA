// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md): furniture in the
// 3D view (P2 Furnish).
//
//   createPieceLayer  every piece drawn on its floor, in any view: at its
//                     floor's height plus its own (z_m), hidden with the
//                     floors above the top one, never cut away with the
//                     walls. Low: flat colours and a soft shadow under what
//                     stands on the floor; High: the builders' finishes and
//                     the sun's shadows. Each piece's root carries its id and
//                     its device (userData.pieceId, .entity_id).
//   createFurnish     Mapping → Furnish: the furniture tool inside the 3D
//                     editor (live_aboard_edit.js), on its draft, so one Save
//                     writes doors, windows, heights and furniture together.
//                     Build (the builders' kinds, a Box, and room sets that
//                     furnish a room along its walls in one step), From a photo,
//                     Library, Import and People & devices (each its own
//                     module, loaded only here; a missing one hides its
//                     button); drag across the floor with the piece's back
//                     snapping to walls; the piece's panel: label, size, the
//                     builder's own settings, colours, Turn, Floor ▲ / ▼ (the
//                     view follows it), Height in room, Duplicate, Delete and
//                     "This is a device…"; the fit checks as warnings. Placed
//                     exactly: typed X, Y, Height and Angle; arrow keys move
//                     the picked piece 1 cm (Shift 10 cm) the way the view is
//                     seen, [ and ] turn it 15° (Shift 1°); while it moves,
//                     two short lines to the nearest walls with how far they
//                     are; "Stand on what's under it" (a lamp onto its table)
//                     and "Hang on wall" at a chosen height. Each is one Undo.
//                     Build ▾ → House → Stairs: a flight placed the same way,
//                     its width and run, straight, L or U, which way it
//                     turns and the floor it goes up to; its rise is always
//                     the gap up to that floor (live_aboard_storey.js).
//                     Floors and walls (2026-11-24): a tap on a room's floor
//                     (nothing picked) opens its panel: its floor material,
//                     its walls' colour, one wall a colour of its own (the
//                     wall marked while its row is pointed at), and its
//                     floor's outside walls (live_aboard_finish.js). Each is
//                     one Undo, kept at Save like the rest.
//                     The robot vacuum's map (2026-11-30, robot_furnish.py):
//                     where the Robot vacuum add-on has a robot linked, Build ▾
//                     and the Robot map button show the robot's map faint under
//                     the house with the furniture shapes it saw in two cleans
//                     or more as dashed outlines; a tap on one says what it
//                     likely is (a bed, an L sofa, an island…) and places the
//                     kind picked, or forgets it ("Not furniture", this browser
//                     only); Place all plain ones takes the clear-cut beds,
//                     sofas, tables and counters in one Undo. Placed, a piece
//                     is "import" with source "robot"; a piece over one of the
//                     shapes can take its size (Size to the robot map). The same
//                     guide helpers as a phone scan's (guides()).
//
// Imports nothing: three.js, the rules (live_aboard_pieces.js) and the
// builders (live_aboard_furniture.js — or null, and every piece is a box)
// are handed in by the view.

const SLOP = 6;                                     // px a press may move and still be a tap
const COL = { sel: "#52b788", warn: "#f59e0b", gap: "#38bdf8" };
const GAP_PX = 20;                                  // a distance's label: this tall on screen, either view
const FAINT_OP = 0.4;                               // a room scan's piece it is unsure of, or outside the drawn rooms: this see-through
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// What is not the 3D view's own (the panel's modules: its words, the Atlas's code, the cards it shares) is asked for
// under the page's stamp, never this view's &retry=n: after a failed download only the 3D view's own files are
// asked for again, and the page keeps one copy of the rest (lights_map.js _laLoad).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn, currentLanguage } = await import(`./i18n.js${_shared}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }), currentLanguage: () => "en" }));
const FLOWS = [["photo", "From a photo", "live_aboard_photo.js", "photoFlow"],
               ["library", "Library", "live_aboard_library.js", "libraryFlow"],
               ["import", "Import", "live_aboard_import.js", "importFlow"],
               ["people", "People & devices", "live_aboard_people.js", "peopleFlow"]];
// The flows' modules that are the 3D view's own: each draws with its house, its rules or its three.js
// (tests/test_import_stamps.py works them out from the imports and holds this list to them).
const OWN_FLOWS = new Set(["live_aboard_library.js", "live_aboard_import.js", "live_aboard_people.js"]);
// What "This is a device…" offers: what a piece of furniture can be.
const DEVICE_DOMAINS = ["light", "media_player", "fan", "switch", "vacuum", "lawn_mower", "climate", "water_heater",
                        "humidifier", "cover", "remote", "valve", "lock", "camera", "input_boolean"];
// A washer, dryer, car or charger often says it runs or charges only through
// a sensor (its power, a running or charging state): those are offered too.
const SENSOR_LIVE = ["run", "charge"], SENSOR_DOMAINS = ["sensor", "binary_sensor"];

const CSS = `
.la3d-furbar{display:contents}
.la3d-furmenu{position:absolute;z-index:6;display:none;max-height:min(420px,calc(100% - 80px));overflow:auto;min-width:200px;
  padding:6px;border-radius:12px;background:rgba(6,14,9,.95);border:1px solid rgba(120,190,155,.26);box-shadow:0 12px 32px rgba(0,0,0,.5)}
.la3d-furmenu.on{display:block}
.la3d-furmenu h5{margin:6px 8px 4px;font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:#94a3b8}
.la3d-furmenu button{all:unset;box-sizing:border-box;display:block;width:100%;padding:7px 10px;border-radius:8px;cursor:pointer;
  color:#e2e8f0;font-size:13px}
.la3d-furmenu button:hover,.la3d-furmenu button:focus-visible{background:rgba(82,183,136,.22)}
.la3d-sheet.fur{max-height:calc(100% - 120px);overflow-y:auto;right:calc(var(--la3d-plan-w, 0px) + 10px)}
@media (max-width:600px){.la3d-sheet.fur{left:10px;right:10px;width:auto;top:auto!important;bottom:58px;max-height:46%}}
.la3d-sheet .la3d-fin{width:100%;box-sizing:border-box;padding:5px 8px;border-radius:8px;border:1px solid rgba(120,190,155,.26);
  background:#0a150e;color:#e2e8f0;font-size:13px}
.la3d-sheet select.la3d-fin{width:auto;max-width:100%}
.la3d-sheet .la3d-cols{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:6px 0}
.la3d-sheet .la3d-cols label{display:flex;gap:5px;align-items:center;font-size:12px;color:rgba(226,240,232,.75)}
.la3d-sheet input[type=color]{width:34px;height:24px;padding:0;border:1px solid rgba(255,255,255,.25);border-radius:6px;background:none}
.la3d-sheet .la3d-sec{margin:10px 0 2px;font-size:11px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;color:#94a3b8}
.la3d-sheet .la3d-warn{margin:8px 0 2px;padding:6px 8px;border-radius:8px;border:1px solid #f59e0b;background:rgba(245,158,11,.1);color:#fde68a;font-size:12px}
.la3d-sheet .la3d-warn div+div{margin-top:3px}
.la3d-sheet .la3d-badge{display:inline-block;margin-left:6px;padding:1px 7px;border-radius:999px;font-size:11px;font-weight:700;
  color:#06210f;background:#52b788;vertical-align:1px}
.la3d-sheet .la3d-ents{max-height:180px;overflow:auto;margin-top:6px;border-radius:8px;border:1px solid rgba(120,190,155,.18)}
.la3d-sheet .la3d-ents button{all:unset;box-sizing:border-box;display:block;width:100%;padding:6px 8px;cursor:pointer;font-size:12px;color:#e2e8f0}
.la3d-sheet .la3d-ents button small{display:block;color:#94a3b8;font-size:11px}
.la3d-sheet .la3d-ents button:hover{background:rgba(82,183,136,.2)}
.la3d-flow{position:absolute;inset:0;z-index:8;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,.5)}
.la3d-flow > div{box-sizing:border-box;width:min(560px,calc(100% - 24px));max-height:calc(100% - 24px);overflow:auto;padding:12px 14px;
  border-radius:14px;background:#0b1410;border:1px solid rgba(120,190,155,.26);color:#e2e8f0;box-shadow:0 12px 32px rgba(0,0,0,.5)}
.la3d-flow h4{margin:0 0 8px;display:flex;gap:8px;align-items:center;font-size:14px}
.la3d-flow h4 span{flex:1}
.la3d-sheet .la3d-xy{display:grid;grid-template-columns:1fr 1fr;gap:6px 10px;margin:4px 0 6px}
.la3d-sheet .la3d-fld{display:flex;align-items:center;gap:5px;min-width:0;font-size:12px;color:rgba(226,240,232,.75)}
.la3d-sheet .la3d-fld span{min-width:42px}
.la3d-sheet .la3d-fld input{min-width:0;flex:1;padding:4px 6px}
.la3d-sheet .la3d-fld small{color:#94a3b8}
.la3d-sheet input.la3d-hang{width:64px;padding:4px 6px}
.la3d-sheet .la3d-keys{margin:6px 0 0;font-size:11px;color:#94a3b8}`;

const num = (v) => (typeof v === "number" && Number.isFinite(v) ? v : null);
const copy = (x) => JSON.parse(JSON.stringify(x));
const mm = (v) => Math.round(v * 1000) / 1000;
const ARROWS = ["ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"];
// The flows' names in the panel's language (FLOWS keeps the English ones), and a name inside a sentence: lower case in
// English, as it is in every other language.
const FLOW_WORDS = { photo: () => t("From a photo"), library: () => t("Library"), import: () => t("Import"), people: () => t("People & devices") };
const low = (s) => (currentLanguage() === "en" ? String(s).toLowerCase() : String(s));
const metres = (v) => `${(Math.round(v * 100) / 100).toFixed(2)} m`;
/** A recipe's size kept to what the server keeps (1 mm to 8 m; house3d_store.py),
 *  whatever a builder or a flow allows, so a Save is never refused for it. */
function inRange(recipe){
  if (!recipe || typeof recipe !== "object") return recipe;
  for (const k of ["width_m", "depth_m", "height_m"]) {
    const v = num(recipe[k]);
    recipe[k] = Math.round(Math.max(0.001, Math.min(8, v === null ? 0.5 : v)) * 1000) / 1000;
  }
  return recipe;
}

/** The name a piece is shown by: its label, else its builder's name, else its kind. */
export function pieceName(p, FURN){
  const label = p && typeof p.label === "string" ? p.label.trim() : "";
  if (label) return label;
  const kind = String((p && p.recipe && p.recipe.kind) || "piece");
  const b = FURN && FURN.FURNITURE && FURN.FURNITURE[kind];
  return (b && b.name) || (kind.charAt(0).toUpperCase() + kind.slice(1)).replace(/_/g, " ");
}
/** A fit check, said plainly (live_aboard_pieces.js fitChecks). */
export function fitText(w, nameOf){
  const other = w.with ? nameOf(w.with) : "";
  switch (w.kind) {
    case "wall": return t("It goes into a wall.");
    case "overlap": return t("It overlaps the {other}.", { other });
    case "door": return t("It is in a door's swing.");
    case "blocks": return w.what === "side" ? t("It blocks a side of the {other}.", { other }) : t("It blocks the front of the {other}.", { other });
    case "blocked": return w.what === "side" ? t("The {other} blocks one of its sides.", { other }) : t("The {other} blocks its front.", { other });
    case "window": return t("It is taller than the sill of the window behind it.");
    case "landing": return t("Its top doesn't land in a room on {floor}.", { floor: w.floor || t("the floor above") });
    case "nofloor": return t("There is no floor above it to go up to.");
    default: return t("It may not fit here.");
  }
}

// ── the pieces, drawn ────────────────────────────────────────────────────────
/**
 * ctx = {THREE, PIECES, FURN (or null), floors() (the view's floors: {fl,
 *        group}), canon(fid) (a piece's floor id as the view names it),
 *        quality() ("low" | "high"), blobTex (a soft round shadow)}
 */
export function createPieceLayer(ctx){
  const { THREE, PIECES } = ctx;
  const drawn = new Map();                  // id -> {root, body, blob, look, F}
  let quality = null;
  const blobMat = new THREE.MeshBasicMaterial({ map: ctx.blobTex || null, color: 0x000000, transparent: true, opacity: 0.42,
    depthWrite: false, polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -4 });
  const blobGeo = new THREE.PlaneGeometry(1, 1).rotateX(-Math.PI / 2);
  const boxGeo = new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0);
  const boxMats = new Map();

  const floorOf = (fid, x = null, y = null) => {
    // A piece standing in a room raised above its floor goes on that room's level.
    const id = ctx.canonAt ? ctx.canonAt(fid, x, y) : ctx.canon ? ctx.canon(fid) : String(fid);
    return ctx.floors().find(F => F.fl.id === id) || null;
  };
  // What a piece is drawn from: its recipe (stairs: with the rise up to the
  // floor they reach now, ctx.recipeOf).
  const recipeOf = (p) => { try { return ctx.recipeOf ? ctx.recipeOf(p) || p.recipe : p.recipe; } catch (_) { return p.recipe; } };
  function body(p){
    const FURN = ctx.FURN ? ctx.FURN() : null;
    if (FURN && typeof FURN.buildPiece === "function") {
      try { return { g: FURN.buildPiece(THREE, recipeOf(p), { quality: quality || "low" }), own: false }; } catch (_) { /* a box, below */ }
    }
    // No builders (or one that threw): a coloured box of its size.
    const s = PIECES.sizeOf(p.recipe), c = (p.recipe && Array.isArray(p.recipe.colors) && p.recipe.colors[0]) || "#9a8b78";
    let m = boxMats.get(c + quality);
    if (!m) { m = quality === "high" ? new THREE.MeshStandardMaterial({ color: c, roughness: 0.8 }) : new THREE.MeshLambertMaterial({ color: c }); boxMats.set(c + quality, m); }
    const g = new THREE.Group(), mesh = new THREE.Mesh(boxGeo, m);
    mesh.scale.set(s.w, s.h, s.d);
    g.add(mesh);
    return { g, own: true };
  }
  // A room scan's piece the scans are unsure of (seen once, with RoomPlan's low confidence), that stands outside every
  // drawn room, or that was seen through an opening beyond the room the scans measured (ws_house3d_import.scan_pieces_of:
  // scan_seen) is drawn lighter, never left out: see-through copies of
  // its materials, its own, freed with its body (the shared ones it was built with stay shared and untouched).
  const faint = (p) => !!(p && p.scan_seen && (p.scan_seen.unsure === true || p.scan_seen.outside === true || p.scan_seen.beyond === true));
  function fade(D){
    const own = new Map();
    D.body.g.traverse((o) => {
      if (!o.isMesh || !o.material) return;
      const one = (m) => { if (!own.has(m)) { const c = m.clone(); c.transparent = true; c.opacity = FAINT_OP * (m.opacity ?? 1); c.depthWrite = false; own.set(m, c); } return own.get(m); };
      o.material = Array.isArray(o.material) ? o.material.map(one) : one(o.material);
    });
    D.faint = [...own.values()];
  }
  function dropBody(D){
    if (D.faint) { for (const m of D.faint) m.dispose(); D.faint = null; }
    if (!D.body) return;
    D.root.remove(D.body.g);
    if (!D.body.own) { const FURN = ctx.FURN ? ctx.FURN() : null; try { if (FURN && FURN.disposePiece) FURN.disposePiece(D.body.g); } catch (_) { /* best effort */ } }
    D.body = null;
  }
  function place(D, p){
    const F = floorOf(p.floor_id, p.x_m, p.y_m);
    if (F !== D.F) {
      if (D.root.parent) D.root.parent.remove(D.root);
      if (D.blob && D.blob.parent) D.blob.parent.remove(D.blob);
      D.F = F;
      if (F) { F.group.add(D.root); if (D.blob) F.group.add(D.blob); }
    }
    if (!F) return false;
    const z = num(p.z_m) ?? 0, s = PIECES.sizeOf(p.recipe);
    D.root.position.set(num(p.x_m) ?? 0, F.fl.elev + z, num(p.y_m) ?? 0);
    D.root.rotation.set(0, PIECES.yawOfRot(p.rotation), 0);
    D.root.userData.pieceId = p.id; D.root.userData.entity_id = p.entity_id || null;
    if (D.blob) {
      D.blob.visible = z < 0.05;                       // only under what stands on the floor
      D.blob.position.set(D.root.position.x, F.fl.elev + 0.012, D.root.position.z);
      D.blob.rotation.set(0, D.root.rotation.y, 0);
      D.blob.scale.set(s.w * 1.3 + 0.2, 1, s.d * 1.3 + 0.2);
    }
    return true;
  }
  function dress(D, p){
    const light = faint(p);
    const look = JSON.stringify(recipeOf(p)) + "|" + quality + (light ? "|faint" : "");
    if (D.look === look && D.body) return false;
    dropBody(D);
    D.body = body(p);
    D.look = look;
    const high = quality === "high";
    D.body.g.traverse((o) => { if (o.isMesh) { o.castShadow = high && !light; o.receiveShadow = high; } });
    if (light) fade(D);
    D.root.add(D.body.g);
    if (!high && !D.blob) { D.blob = new THREE.Mesh(blobGeo, blobMat); D.blob.renderOrder = 2; if (D.F) D.F.group.add(D.blob); }
    if (high && D.blob) { if (D.blob.parent) D.blob.parent.remove(D.blob); D.blob = null; }
    return true;
  }
  function remove(id){
    const D = drawn.get(id);
    if (!D) return;
    dropBody(D);
    if (D.root.parent) D.root.parent.remove(D.root);
    if (D.blob && D.blob.parent) D.blob.parent.remove(D.blob);
    drawn.delete(id);
  }
  return {
    /** Draw `pieces` ({id: piece}); `rebuilt`: the floors were made afresh
     *  (their groups are new). True when anything changed. */
    sync(pieces, rebuilt = false){
      const want = pieces && typeof pieces === "object" ? pieces : {};
      const q = ctx.quality() === "high" ? "high" : "low";
      let changed = q !== quality;
      quality = q;
      for (const id of [...drawn.keys()]) if (!want[id]) { remove(id); changed = true; }
      for (const [id, p] of Object.entries(want)) {
        if (!p || typeof p !== "object" || !p.recipe) continue;
        let D = drawn.get(id);
        if (!D) { D = { root: new THREE.Group(), body: null, blob: null, look: null, F: null }; D.root.name = "piece:" + id; drawn.set(id, D); changed = true; }
        if (rebuilt) { D.F = null; if (D.root.parent) D.root.parent.remove(D.root); if (D.blob && D.blob.parent) D.blob.parent.remove(D.blob); }
        if (dress(D, p)) changed = true;
        const before = D.root.position.toArray().join() + D.root.rotation.y + (D.F && D.F.fl.id);
        place(D, p);
        if (before !== D.root.position.toArray().join() + D.root.rotation.y + (D.F && D.F.fl.id)) changed = true;
      }
      return changed;
    },
    /** One piece moved (a drag, a turn, its height): placed again, nothing rebuilt. */
    move(id, p){
      const D = drawn.get(id);
      if (!D || !p) return false;
      return place(D, p);
    },
    rootOf(id){ const D = drawn.get(id); return D && D.F ? D.root : null; },
    /** Every drawn piece on a floor that is showing: {id, root, F}. */
    shown(){ return [...drawn.entries()].filter(([, D]) => D.F && D.F.group.visible).map(([id, D]) => ({ id, root: D.root, F: D.F })); },
    state(){
      return [...drawn.entries()].map(([id, D]) => ({ id, floor: D.F ? D.F.fl.id : null, shown: !!(D.F && D.F.group.visible),
        at: D.root.position.toArray().map(v => Math.round(v * 1000) / 1000), yaw: Math.round(D.root.rotation.y * 1000) / 1000,
        box: !!(D.body && D.body.own), blob: !!(D.blob && D.blob.visible), shadows: !!(D.body && D.body.g.children.some(o => o.castShadow)),
        h: D.body && D.body.g.userData && D.body.g.userData.size ? D.body.g.userData.size.h : null,
        // A stair drawn without its rails (the ⋯ list's Railings off on this screen).
        noRails: !!(D.body && D.body.g.userData && D.body.g.userData.recipe && (D.body.g.userData.recipe.params || {}).rails_shown === false) }));
    },
    dispose(){
      for (const id of [...drawn.keys()]) remove(id);
      blobGeo.dispose(); blobMat.dispose(); boxGeo.dispose();
      for (const m of boxMats.values()) m.dispose();
      boxMats.clear();
    },
  };
}

// ── the Furnish tool ─────────────────────────────────────────────────────────
/**
 * ctx = {THREE, HOUSE, PIECES, FURN() (the builders or null), root, guard,
 *        tools (the editor's toolbar, the buttons go in it), sheet (its
 *        panel element), layer (createPieceLayer), draft() (the editor's
 *        draft, or null), change(fn, group, moves), redraw(), render(),
 *        hint(text, bad), floors(), topFloor() (the floor the view shows on
 *        top), setTopFloor(fid), viewAt(x, y) → {camera, rect} | null,
 *        centre() → [x, y] (the 3D view's middle on the plan), host() →
 *        {callWS, toast, settings, states, entities}, base (import.meta.url
 *        search, for the flows' modules), paintEditor(), scan() / robot()
 *        (the guides beside the file: a phone scan's furniture, the robot
 *        vacuum map's; {id: piece} or null), robotMap() (the robot's map
 *        picture: {floor_id, png_base64, w, h, to_m} or null), pref (this
 *        browser's store: {get(k), set(k, text)})}
 */
// "Not furniture": the robot's shapes this browser was told to forget (their ids keep across cleans).
const ROBOT_GONE_KEY = "robot_furniture_dismissed";
const ROBOT_GONE_MAX = 300;
// Kinds whose depth runs along the shape's long side (a bed's length is its depth).
const LONG_DEPTH = new Set(["bed", "wc"]);
// The labels a robot shape's kind may come with (robot_furnish.rank), in the panel's language.
const LABEL_WORDS = { Island: () => t("Island") };
const labelWord = (l) => (LABEL_WORDS[l] ? LABEL_WORDS[l]() : String(l));
const CONF_WORDS = { named: () => t("The robovac named it"), likely: () => t("Likely"), maybe: () => t("Maybe"), unsure: () => t("Not sure") };
export function createFurnish(ctx){
  const { THREE, PIECES, root, guard } = ctx;
  let sel = null, gesture = null, menuOpen = false, picker = null, flowEl = null, flowGen = 0, shownNow = false, lastDrag = null;
  let flowStop = null;                               // the open flow's AbortController: closing it ends the flow
  let fitHint = null;                                // a fit warning the hint shows, until it no longer applies
  let mods = null;                                   // the flows: {photo, library, import, people} → their function
  let share = null;                                  // the library's shareFlow (P4), when it has one
  let lastCam = null;                                // the camera of the view last pressed: the arrow keys go its way
  let burst = null;                                  // arrow keys or [ ] held: one Undo for the run ({id, g, t})
  let measure = false;                               // the lines to the walls show (while it moves, after a nudge)
  let hangAt = null;                                 // Hang on wall's height for the picked piece ({id, v})
  let roomSel = null;                                // the room whose floor and walls the panel shows ({fid, name})
  let wallMark = null;                               // the wall of it marked ({fid, name, i}), and whether each wall is listed
  let eachWall = false;
  let robotOn = false;                               // the robot's map and its shapes shown (Robot map)
  let robotPick = null;                              // the robot's shape whose panel is open (its id)
  const FURN = () => (ctx.FURN ? ctx.FURN() : null);
  const cur = () => { const d = ctx.draft(); return d ? d.cur : null; };
  /** The changes the draft holds now (one Save takes at most so many). */
  const pendingCount = () => { const d = ctx.draft(), ch = d && typeof d.changes === "function" ? d.changes() : null;
    return ch ? Object.values(ch).reduce((n, sec) => n + Object.keys(sec || {}).length, 0) : 0; };
  const pieceOf = (id) => { const c = cur(); return (c && c.pieces && c.pieces[id]) || null; };
  /** The opt-in report's count of a Furnish action (the view's own sender; never an error). */
  const tele = (name) => { try { if (typeof ctx.count === "function") ctx.count(name); } catch (_) { /* the report is never the error */ } };

  // ── the page ──────────────────────────────────────────────────────────────
  const d = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const btn = (text, title, act, cls) => {
    const b = d("button", cls, text);
    b.type = "button"; b.title = title;
    b.addEventListener("click", guard((e) => { e.stopPropagation(); act(e); }));
    return b;
  };
  const seg = (...items) => { const s = d("span", "lv-zoomseg"); for (const b of items) s.appendChild(b); return s; };
  const style = d("style");
  style.textContent = CSS;
  root.appendChild(style);
  const bBuild = btn(t("Build ▾"), t("Add a piece of furniture or a device"), () => toggleMenu());
  bBuild.setAttribute("aria-haspopup", "menu");
  const flowBtns = {};
  for (const [k] of FLOWS) { const label = FLOW_WORDS[k](); flowBtns[k] = btn(label, label, () => openFlow(k)); flowBtns[k].style.display = "none"; }
  const bRobot = btn(t("Robovac map"), t("The robovac's map under the house, and the furniture it drove round as dashed outlines: tap one to say what it is"), () => setRobot(!robotOn));
  bRobot.setAttribute("data-la3d-robot", "bar");
  bRobot.style.display = "none";
  const bar = seg(bBuild, ...FLOWS.map(([k]) => flowBtns[k]), bRobot);
  bar.classList.add("la3d-furbar-seg");
  bar.style.display = "none";
  ctx.tools.insertBefore(bar, ctx.tools.firstChild);
  const menu = d("div", "la3d-furmenu");
  menu.setAttribute("role", "menu");
  root.appendChild(menu);

  // ── marks: the selected piece's outline ───────────────────────────────────
  const outlineGeo = new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1).translate(0, 0.5, 0));
  const outlineMat = new THREE.LineBasicMaterial({ color: COL.sel, depthTest: false, transparent: true, opacity: 0.95 });
  const outline = new THREE.LineSegments(outlineGeo, outlineMat);
  outline.renderOrder = 40; outline.visible = false; outline.frustumCulled = false;

  // ── marks: how far the walls are ──────────────────────────────────────────
  // Two short lines from the piece's sides to the nearest walls, each with
  // its distance on a label the same size on screen in the 3D view and in
  // the plan; on top of everything, as the outline is.
  const _vp = new THREE.Vector4(), _wp = new THREE.Vector3();
  function textSprite(){
    const c = document.createElement("canvas");
    c.width = 192; c.height = 48;
    const tex = new THREE.CanvasTexture(c);
    tex.colorSpace = THREE.SRGBColorSpace;
    const mat = new THREE.SpriteMaterial({ map: tex, transparent: true, depthTest: false, depthWrite: false });
    const sp = new THREE.Sprite(mat);
    sp.renderOrder = 42; sp.frustumCulled = false; sp.visible = false;
    sp.onBeforeRender = (renderer, scene, camera) => {
      renderer.getCurrentViewport(_vp);
      const H = _vp.w / (renderer.getPixelRatio() || 1) || 600;
      let mpp;
      if (camera.isOrthographicCamera) mpp = (camera.top - camera.bottom) / (camera.zoom || 1) / H;
      else { sp.getWorldPosition(_wp); mpp = 2 * Math.tan((camera.fov || 40) * Math.PI / 360) * _wp.distanceTo(camera.position) / H; }
      sp.scale.set(GAP_PX * mpp * 4, GAP_PX * mpp, 1);
      sp.updateMatrixWorld();
    };
    let text = null;
    return { sp, tex, mat, get text(){ return text; },
      set(t){
        if (t === text) return;
        text = t;
        const g = c.getContext("2d");
        g.clearRect(0, 0, 192, 48);
        g.beginPath();
        if (g.roundRect) g.roundRect(26, 4, 140, 40, 20); else g.rect(26, 4, 140, 40);
        g.fillStyle = "rgba(6,14,9,0.88)"; g.fill();
        g.lineWidth = 2; g.strokeStyle = COL.gap; g.stroke();
        g.fillStyle = "#e0f2fe"; g.font = "700 26px system-ui, \"Segoe UI\", Roboto, sans-serif";
        g.textAlign = "center"; g.textBaseline = "middle";
        g.fillText(t, 96, 26);
        tex.needsUpdate = true;
      } };
  }
  const gapGeo = new THREE.BoxGeometry(1, 1, 1);
  const gapMat = new THREE.MeshBasicMaterial({ color: COL.gap, transparent: true, opacity: 0.95, depthTest: false, depthWrite: false });
  const gapMarks = [0, 1].map(() => {
    const line = new THREE.Mesh(gapGeo, gapMat);
    line.renderOrder = 41; line.frustumCulled = false; line.visible = false;
    return { line, label: textSprite() };
  });
  let gapsNow = [];

  // ── the current floor, its walls, doors and pieces ────────────────────────
  const floorById = (fid) => ctx.floors().find(F => F.fl.id === String(fid)) || null;
  /** "up to" / "down to" a floor, or just "to" one on the same storey. */
  const towards = (from, to, dir) => (from && to && Math.abs(from.fl.elev - to.fl.elev) <= 1e-3 ? "to" : dir > 0 ? "up to" : "down to");
  // The two sentences it is said in, whole.
  const moveIt = (how, floor) => (how === "to" ? t("Move it to {floor}", { floor }) : how === "up to" ? t("Move it up to {floor}", { floor }) : t("Move it down to {floor}", { floor }));
  const movedTo = (how, floor) => (how === "to" ? t("Moved to {floor}.", { floor }) : how === "up to" ? t("Moved up to {floor}.", { floor }) : t("Moved down to {floor}.", { floor }));
  const ceilOf = (F) => F.fl.h - ctx.HOUSE.SLAB_T;
  const wallsOf = (F) => (F ? F.pieces.map(P => ({ ...P.pc, els: P.els })) : []);
  function sceneOf(p){
    const F = floorById(p.floor_id), walls = wallsOf(F);
    const doors = F ? PIECES.doorSwings(walls, (pc) => ctx.HOUSE.openingSwing(pc, F.rooms, pc.override || null)) : [];
    const c = cur(), others = Object.values((c && c.pieces) || {}).filter(o => o.floor_id === p.floor_id && o.id !== p.id);
    return { walls, doors, others, B: FURN() };
  }
  const checksOf = (p) => PIECES.fitChecks(p, sceneOf(p)).concat(stairChecks(p));
  const nameOf = (id) => { const p = pieceOf(id); return p ? pieceName(p, FURN()).toLowerCase() : "piece"; };

  // ── adding ────────────────────────────────────────────────────────────────
  /** The floor a new piece goes on: the top floor showing, or another
   *  indoor floor on the same storey (Main and Garage) whose rooms are
   *  under the view's centre. */
  function addFloor(){
    const F = ctx.topFloor();
    if (!F) return null;
    const [cx, cy] = ctx.centre() || [0, 0];
    const under = (G) => G.rooms.some(r => !r.outdoor && Array.isArray(r.pts) && r.pts.length >= 3 && ctx.HOUSE.inPoly(cx, cy, r.pts));
    if (under(F)) return F;
    return ctx.floors().find(G => G !== F && G.group.visible && !G.fl.outdoor && Math.abs(G.fl.elev - F.fl.elev) <= 1e-3 && under(G)) || F;
  }
  function spotHere(F){
    const [cx, cy] = ctx.centre() || [0, 0];
    return PIECES.spotFor(F ? F.rooms : [], cx, cy);
  }
  function recipeFor(kind){
    const B = FURN();
    if (B && typeof B.defaultRecipe === "function") { try { return B.defaultRecipe(kind); } catch (_) { /* a box */ } }
    return { kind: "box", params: {}, colors: ["#9a8b78"], width_m: 0.6, depth_m: 0.6, height_m: 0.6 };
  }
  /** Pieces into the draft, as one step: each on the current floor in the
   *  room under the view's centre unless it says where it goes; the last
   *  one selected. */
  function add(list, extra = null, what = t("Added")){
    const F = addFloor();
    if (!F) { ctx.hint(t("Show a floor first: there is nowhere to put it."), true); return; }
    const spot = spotHere(F);
    let last = null;
    const ok = ctx.change((c) => {
      for (const item of list) {
        let p = item.piece ? copy(item.piece) : PIECES.makePiece(item.recipe, F.fl.id, spot, item.origin || "build");
        if (item.piece && (typeof p.floor_id !== "string" || num(p.x_m) === null || num(p.y_m) === null)) {
          const made = PIECES.makePiece(p.recipe, F.fl.id, spot, p.origin || item.origin || "import");
          p = { ...made, ...p, floor_id: made.floor_id, x_m: made.x_m, y_m: made.y_m, rotation: num(p.rotation) ?? made.rotation };
        }
        if (!PIECES.PIECE_ID.test(String(p.id))) p.id = PIECES.newPieceId();
        if (item.library_id) p.library_id = item.library_id;
        p.z_m = num(p.z_m) ?? 0;
        inRange(p.recipe);
        stairFix(p);                                    // stairs: up to the floor above, their rise its gap
        if (item.square) squareInRoom(p);               // a guess or an import: squared to its room's walls
        const PF = floorById(p.floor_id);              // under its floor's ceiling, as every other way in keeps it
        if (PF) p.z_m = PIECES.clampZ(p.z_m, ceilOf(PF), PIECES.sizeOf(p.recipe).h);
        c.pieces[p.id] = p;
        last = p;
      }
      if (extra) extra(c);
    });
    if (!ok) return;
    if (last) select(last.id);
    ctx.redraw();
    ctx.hint(last ? t("{what}: {name}. Drag it into place; nothing is kept until Save.", { what, name: pieceName(last, FURN()) }) : `${what}.`);
  }
  function buildMenu(){
    menu.innerHTML = "";
    const B = FURN(), kinds = B && Array.isArray(B.FURNITURE_KINDS) ? B.FURNITURE_KINDS : [];
    // Furniture, then the kitchen's and the bathroom's under their own headings, then devices.
    const groups = [["furniture", t("Furniture")], ["kitchen", t("Kitchen")], ["bath", t("Bathroom")], ["device", t("Devices")]];
    const headingOf = (def) => { const g = def.group || "furniture"; return g === "furniture" && (def.category === "kitchen" || def.category === "bath") ? def.category : g; };
    // The builders' box ("other") goes last, on its own; with no builders
    // here (the module missing or broken) a box is still something to place.
    const boxKind = kinds.includes("other") ? "other" : "box";
    // Ready-made pieces first (the builders' STARTER_SET: the preview's sofa
    // and bed, then the everyday pieces), each placed like any other.
    const starters = B && Array.isArray(B.STARTER_SET) ? B.STARTER_SET.filter(s => s && s.name && s.recipe) : [];
    // A phone's room scan of this floor (owner, 2026-11-16): its furniture as a first guess, for a floor with nothing
    // on it to pick yet. Listed only where the scan has pieces no placed piece already stands on.
    const AF = addFloor(), guess = AF ? guessOf(null, AF.fl.id) : null;
    if (guess && guess.list.length) {
      menu.appendChild(d("h5", null, t("From a room scan")));
      const gb = btn(t("Place the scan's guess ({n})", { n: guess.list.length }), t("Put the furniture a phone's room scan saw on this floor here, where it stood. A guess to drag and change; one Undo takes it all back"),
        () => { closeMenu(); placeGuess(guess); });
      gb.setAttribute("data-la3d-scan-fill", "menu");
      menu.appendChild(gb);
    }
    // The robot vacuum's map (2026-11-30): its shapes on this floor, and the clear-cut ones in one step; and
    // (2026-12-13) the doorways and openings its map data names, on the floor it is linked to.
    const rLeft = AF ? robotLeft(AF.fl.id) : [], rGuess = AF ? guessOf(null, AF.fl.id, "robot") : null, rDoors = robotDoorsHere();
    const rFloors = !!(ctx.robotMap && ctx.robotMap() && ctx.robotMap().dreame && ctx.FIN && floorById(ctx.robotMap().floor_id));
    if (rLeft.length || rDoors || rFloors) {
      menu.appendChild(d("h5", null, t("From the robovac's map")));
    }
    if (rFloors) {
      const fb = btn(t("Floors from the robovac"),
        t("Each room's floor from the robovac: the floor type its app keeps for the room, and what its camera's photos show, read by the AI chosen in Settings → AI. One Undo takes them all back"),
        () => { closeMenu(); robotFloors(); });
      fb.setAttribute("data-la3d-robot", "floors");
      menu.appendChild(fb);
    }
    if (rDoors) {
      const ob = btn(t("Doorways and openings"),
        t("Where the robovac's map shows a way from one room to the next: a doorway where it is a door's width, an opening where it is wider, cut into the walls. One Undo takes them all back"),
        () => { closeMenu(); robotDoors(); });
      ob.setAttribute("data-la3d-robot", "doors");
      menu.appendChild(ob);
    }
    if (rLeft.length) {
      const sb = btn(robotOn ? t("Hide the robovac's map") : tn(rLeft.length, "Show the robovac's map ({n} shape)", "Show the robovac's map ({n} shapes)"),
        t("The robovac's map under the house, and the furniture it drove round as dashed outlines: tap one to say what it is"), () => { closeMenu(); setRobot(!robotOn); });
      sb.setAttribute("data-la3d-robot", "show");
      menu.appendChild(sb);
      // Rugs and Furniture: what Place all plain ones (and the robot card's Build) lays out.
      const rk = robotKinds(), kr = d("div");
      kr.style.cssText = "display:flex;gap:6px;flex-wrap:wrap";
      kr.setAttribute("data-la3d-robot", "kinds");
      for (const [key, on, name] of [["robot_build_rugs", rk.rugs, t("Rugs")], ["robot_build_furniture", rk.furniture, t("Furniture")]]) {
        const kb = btn(`${on ? "✓ " : ""}${name}`, t("Lay out the robovac map's {what} too, or not", { what: name.toLowerCase() }),
          () => setRobotKind(key, !on));
        kb.setAttribute("role", "switch");
        kb.setAttribute("aria-checked", on ? "true" : "false");
        kb.setAttribute("data-la3d-robot", key);
        kr.appendChild(kb);
      }
      menu.appendChild(kr);
      if (rGuess && rGuess.list.length) {
        const pb = btn(t("Place all plain ones ({n})", { n: rGuess.list.length }),
          t("The beds, sofas, tables and counters the robovac's map shows plainly, placed where they stand. A guess to drag and change; one Undo takes them all back"),
          () => { closeMenu(); placeGuess(rGuess, "robot"); });
        pb.setAttribute("data-la3d-robot", "plain");
        menu.appendChild(pb);
      }
    }
    if (starters.length) {
      menu.appendChild(d("h5", null, t("Starter set")));
      for (const s of starters) menu.appendChild(btn(s.name, t("Add a {name}, ready made", { name: low(s.name) }), () => { closeMenu(); add([{ recipe: copy(s.recipe) }]); }));
    }
    // Room sets (2026-11): one tap furnishes the room in the middle of the view along its walls.
    const sets = B && Array.isArray(B.ROOM_SETS) && typeof PIECES.layoutSet === "function" ? B.ROOM_SETS.filter(s => s && s.name) : [];
    if (sets.length) {
      menu.appendChild(d("h5", null, t("Room sets")));
      for (const set of sets) {
        menu.appendChild(btn(set.name, t("Furnish the room in the middle of the view: {what}, along its walls. One Undo takes it all back", { what: set.about || low(set.name) }),
          () => { closeMenu(); placeSet(set); }));
      }
    }
    for (const [g, title] of groups) {
      const ks = kinds.filter(k => k !== boxKind && B.FURNITURE[k] && headingOf(B.FURNITURE[k]) === g);
      if (!ks.length) continue;
      menu.appendChild(d("h5", null, title));
      for (const k of ks) menu.appendChild(btn(B.FURNITURE[k].name || k, t("Add a {name}", { name: B.FURNITURE[k].name || k }), () => { closeMenu(); add([{ recipe: recipeFor(k) }]); }));
    }
    // The house itself: stairs (not furniture; never offered by a photo).
    if (B && B.FURNITURE && B.FURNITURE.stairs && ctx.STOREY) {
      menu.appendChild(d("h5", null, t("House")));
      menu.appendChild(btn(t("Stairs"), t("Stairs up to the floor above: straight, L, U, or round two or three landings"), () => { closeMenu(); add([{ recipe: recipeFor("stairs") }]); }));
      // Settings → AI → Stairs from your floor plans (off until chosen): the AI Task reads them.
      // Under the master switch over every AI map-building feature (ai_plans_enabled, 2026-11).
      const hs = (ctx.host() || {}).settings || {};
      if (hs.ai_plans_enabled === true && hs.ai_stairs_enabled === true && String(hs.atlas_3d_ai_task_entity || "").startsWith("ai_task.")) {
        menu.appendChild(btn(t("Read stairs off the plans (AI)"),
          t("Your AI Task looks for the stairs on each floor plan you placed and adds what it finds as a first guess to check: drag, turn or delete them; nothing is kept until Save"),
          () => { closeMenu(); readPlanStairs(); }));
      }
      let guesses = [];
      try { guesses = stairGuesses(); } catch (_) { guesses = []; }   // a guess never costs the menu
      if (guesses.length) {
        menu.appendChild(btn(t("Stairs in stair rooms ({n})", { n: guesses.length }),
          t("A flight in each room called Stairs, Stairwell or Staircase that has none yet ({rooms}): squared to its walls and sized to the room, a first guess to drag into place", { rooms: guesses.map(g => g.room).join(", ") }),
          () => { closeMenu(); add(guesses.map(g => ({ piece: g.piece })), null, t("A first guess")); }));
      }
    }
    menu.appendChild(d("h5", null, t("Other")));
    menu.appendChild(btn(t("Box"), t("A plain box of any size: anything with no builder of its own"), () => { closeMenu(); add([{ recipe: recipeFor(boxKind) }]); }));
  }
  /** A room set (the builders' ROOM_SETS) into the room in the middle of the
   *  view, along its walls (PIECES.layoutSet: inside the room, backs to its
   *  walls, past doors, windows and what already stands there), as one step:
   *  one Undo takes it all back. What finds no room is left out, and said. */
  function placeSet(set){
    const F = addFloor();
    if (!F) { ctx.hint(t("Show a floor first: there is nowhere to put it."), true); return; }
    const spot = spotHere(F), room = spot && spot.room;
    if (!room || room.outdoor || !Array.isArray(room.pts) || room.pts.length < 3) {
      ctx.hint(t("Put a room in the middle of the view first: a set goes along its walls."), true);
      return;
    }
    const walls = wallsOf(F), doors = PIECES.doorSwings(walls, (pc) => ctx.HOUSE.openingSwing(pc, F.rooms, pc.override || null));
    const c = cur(), others = Object.values((c && c.pieces) || {}).filter(o => o && String(o.floor_id) === String(F.fl.id));
    const got = PIECES.layoutSet(set, room.pts, walls, { others, doors, B: FURN() });
    const where = room.name ? String(room.name) : t("this room");
    if (!got.pieces.length) { ctx.hint(t("Nothing from the {set} set fits in {where}.", { set: low(set.name), where }), true); return; }
    add(got.pieces.map(q => ({ piece: { ...PIECES.makePiece(q.recipe, F.fl.id, { x: q.x_m, y: q.y_m, rotation: q.rotation }, "build"), z_m: q.z_m } })));
    tele("house3d_room_set");                                // the opt-in report: a set placed (never which, or where)
    const n = got.pieces.length, out = got.left_out;
    ctx.hint(tn(n, "{set} in {where}: {n} piece", "{set} in {where}: {n} pieces", { set: set.name, where }) + (out ? "; " + t("{n} more had no room", { n: out }) : "") + ". "
      + t("Drag them into place; one Undo takes the set away. Nothing is kept until Save."));
  }
  function toggleMenu(){ if (menuOpen) closeMenu(); else { buildMenu(); menuOpen = true; placeMenu(); menu.classList.add("on"); } }
  function closeMenu(){ menuOpen = false; menu.classList.remove("on"); }
  function placeMenu(){
    const r0 = root.getBoundingClientRect(), r = bBuild.getBoundingClientRect();
    menu.style.left = `${Math.max(6, Math.min(r.left - r0.left, r0.width - 220))}px`;
    menu.style.top = `${r.bottom - r0.top + 6}px`;
  }

  // ── the flows (contracts §4) ──────────────────────────────────────────────
  /** One of its optional modules (a flow's; the photo's shrinking, the robot link's map data), or null when it
   *  cannot be loaded: only its button does nothing then. One the 3D view owns (OWN_FLOWS) comes at the view's own
   *  address, a retry's too; the others are the panel's, under the page's stamp (_shared above). */
  async function modOf(file){
    const stamp = OWN_FLOWS.has(file) ? ctx.base || "" : _shared;
    return await import(`./${file}${stamp}`).catch(() => null);
  }
  async function loadFlows(){
    if (mods) return mods;
    mods = {};
    await Promise.all(FLOWS.map(async ([k, , file, fn]) => {
      const m = await modOf(file);
      mods[k] = m && typeof m[fn] === "function" ? m[fn] : null;
      // Share only once the shared library's server is live (live_aboard_library.js).
      if (k === "library" && m && typeof m.shareFlow === "function" && m.LIBRARY_SERVER_LIVE !== false) share = m.shareFlow;
    }));
    for (const [k] of FLOWS) flowBtns[k].style.display = mods[k] ? "" : "none";
    return mods;
  }
  /** ✕, leaving Furnish or another flow opening: the flow is told (ctx.signal),
   *  so it ends and lets go of what it holds (a thumbnail or preview renderer). */
  function closeFlow(){ flowGen++; if (flowStop) { flowStop.abort(); flowStop = null; } if (flowEl) { flowEl.remove(); flowEl = null; } }
  async function openFlow(k, piece = null){
    closeMenu();
    const fn = k === "share" ? share : mods && mods[k];
    if (!fn) return;
    closeFlow();
    const gen = flowGen, host = ctx.host() || {}, F = addFloor();
    flowStop = typeof AbortController === "function" ? new AbortController() : null;
    const spot = F ? spotHere(F) : null;
    flowEl = d("div", "la3d-flow");
    const card = d("div"), h = d("h4"), body = d("div");
    h.appendChild(d("span", null, k === "share" ? "Share" : FLOW_WORDS[k]()));
    h.appendChild(btn("✕", t("Close"), () => closeFlow(), "la3d-x"));
    card.append(h, body);
    flowEl.appendChild(card);
    root.appendChild(flowEl);
    const callWS = typeof host.callWS === "function" ? host.callWS : () => Promise.reject(new Error(t("no connection")));
    const fctx = { el: body, callWS, wsCall: callWS, toast: (t, bad) => (host.toast ? host.toast(t, bad) : ctx.hint(t, bad)),
                   settings: host.settings || {}, floor: F ? { id: F.fl.id, name: F.fl.name } : null,
                   room: spot && spot.room ? { name: spot.room.name } : null, recipeTools: FURN(), signal: flowStop ? flowStop.signal : null,
                   draft: cur() ? copy(cur()) : null,      // what the house is now, unsaved work and all
                   pending: pendingCount() };              // how many changes that unsaved work already puts in the next Save
    let r = null;
    try { r = await (k === "share" ? fn(fctx, copy(piece)) : fn(fctx)); } catch (err) { r = null; if (gen === flowGen) ctx.hint(t("That didn't work: {why}", { why: String((err && err.message) || err) }), true); }
    if (gen !== flowGen) return;                     // closed meanwhile: what it found is dropped
    closeFlow();
    if (r && typeof r === "object") take(k, r, piece);
  }
  /** What a flow found, into the draft as one step. */
  function take(k, r, piece){
    if (k === "share" && piece && typeof r.submission_id === "string") {
      if (ctx.change((c) => { if (c.pieces[piece.id]) c.pieces[piece.id].submission_id = r.submission_id; })) { ctx.hint(t("Shared: Save keeps the link to it.")); sheet(); }
    } else if (k === "photo" && r.recipe) {
      const recipe = r.details && typeof r.details === "object" ? { ...r.recipe, details: r.details } : r.recipe;
      add([{ recipe, origin: "photo" }], null, t("From the photo"));
    } else if (k === "library" && r.recipe) {
      add([{ recipe: r.recipe, origin: "library", library_id: r.library_id || null }], null, t("From the library"));
    } else if (k === "import") {
      // Stairs from a file come in squared to their room's walls when they are nearly so.
      const list = Object.values(r.pieces || {}).filter(p => p && p.recipe)
        .map(p => ({ piece: { ...p, origin: "import" }, square: !!(ctx.STOREY && ctx.STOREY.isStairs(p)) }));
      const ops = r.openings && typeof r.openings === "object" ? r.openings : null;
      add(list, ops ? (c) => { for (const [id, o] of Object.entries(ops)) { if (o === null) delete c.openings[id]; else c.openings[id] = copy(o); } } : null, t("Imported"));
    } else if (k === "people") {
      const ok = ctx.change((c) => {
        for (const s of ["figures", "devices"]) {
          for (const [id, v] of Object.entries((r[s] && typeof r[s] === "object") ? r[s] : {})) {
            if (v === null) delete c[s][id]; else c[s][id] = copy(v);
          }
        }
      });
      if (ok) { ctx.redraw(); ctx.hint(t("People and devices changed: nothing is kept until Save.")); }
    }
  }

  // ── selecting, and the panel ──────────────────────────────────────────────
  function select(id){
    if (fitHint && id !== sel) { fitHint = null; ctx.hint(""); }   // that warning was another piece's
    sel = id && pieceOf(id) ? id : null;
    if (sel) { roomSel = null; wallMark = null; floorsAsk = null; }
    picker = null;
    if (id !== (hangAt && hangAt.id)) hangAt = null;
    measure = false; burst = null;
    sheet();
    paint3d();
    ctx.paintEditor();
  }
  function edit(fn, group = null, moves = false){
    if (!sel) return false;
    const id = sel;
    return ctx.change((c) => { const p = c.pieces[id]; if (p) fn(p, c); }, group, moves ? { piece: id } : null);
  }
  const row = (label, input, value) => {
    const r = d("label", "la3d-row");
    r.append(d("span", null, label), input, value || d("b"));
    return r;
  };
  function slider(label, min, max, step, value, fmt, onInput, name = label){
    const inp = d("input");
    inp.type = "range"; inp.min = String(min); inp.max = String(max); inp.step = String(step); inp.value = String(value);
    inp.setAttribute("aria-label", name);
    const out = d("b", null, fmt(value));
    const gen = `slide:${label}:${sel}:${Math.random()}`;
    inp.addEventListener("input", guard(() => { const v = Number(inp.value); out.textContent = fmt(v); onInput(v, gen); }));
    inp.addEventListener("change", guard(() => { ctx.redraw(); sheet(); }));
    return row(label, inp, out);
  }
  function sheet(){
    const el = ctx.sheet;
    if (!ctx.active()) return false;                    // the editor's other tools own the panel then
    const p = sel ? pieceOf(sel) : null;
    if (!p && robotPick) { sel = null; return robotSheet(el); }
    if (!p && floorsAsk) { sel = null; return floorsSheet(el); }
    if (!p && roomSel) { sel = null; return roomSheet(el); }
    if (!p) { sel = null; el.innerHTML = ""; el.classList.remove("on", "fur"); return false; }
    el.innerHTML = "";
    el.classList.add("fur");
    const B = FURN(), kind = String(p.recipe.kind || ""), spec = B && B.FURNITURE ? B.FURNITURE[kind] : null;
    // The name in the house, and the device it is.
    const h = d("h4");
    const title = d("span", null, pieceName(p, B));
    if (p.entity_id) title.appendChild(d("span", "la3d-badge", "linked"));
    h.append(title, btn("✕", t("Close"), () => select(null), "la3d-x"));
    el.appendChild(h);
    // Under its name: what it is (once it has a name of its own) and where it came from.
    const what = [p.label ? (spec ? spec.name : pieceName({ recipe: { kind } }, null)) : null,
                  { photo: t("From a photo"), library: t("From the library"), import: t("Imported") }[p.origin] || null].filter(Boolean).join(" · ");
    if (what) el.appendChild(d("p", "la3d-sub", what));
    const lab = d("input", "la3d-fin");
    lab.type = "text"; lab.maxLength = 60; lab.placeholder = t("Its name in the house (optional)"); lab.value = p.label || "";
    lab.addEventListener("change", guard(() => { edit((q) => { q.label = [...lab.value].filter(ch => ch >= " " && ch !== "\u007f").join("").trim().slice(0, 60); }); sheet(); }));
    lab.addEventListener("keydown", (e) => e.stopPropagation());
    el.appendChild(lab);
    // Size.
    el.appendChild(d("div", "la3d-sec", t("Size")));
    const S = PIECES.sizeOf(p.recipe), lim = (k, i, dflt) => (spec && spec.size && Array.isArray(spec.size[k]) ? spec.size[k][i] : dflt);
    const stairs = !!(ctx.STOREY && ctx.STOREY.isStairs(p));     // their height is the rise: never set by hand
    for (const [k, label, name] of stairs ? [["width_m", t("Width"), t("Width")], ["depth_m", t("Run"), t("Run")]]
      : [["width_m", "W", t("Width")], ["depth_m", "D", t("Depth")], ["height_m", "H", t("Height")]]) {
      const lo = Math.max(PIECES.SIZE_MIN_M, lim(k, 0, PIECES.SIZE_MIN_M)), hi = Math.min(PIECES.SIZE_MAX_M, lim(k, 1, k === "height_m" ? 3 : 4));
      const v = k === "width_m" ? S.w : k === "depth_m" ? S.d : S.h;
      el.appendChild(slider(label, Math.min(lo, v), Math.max(hi, v), 0.01, v, metres, (val, g) => edit((q) => {
        q.recipe[k] = Math.round(val * 1000) / 1000;
        tidyRecipe(q);
        if (k === "height_m") { const F = floorById(q.floor_id); if (F) q.z_m = PIECES.clampZ(q.z_m, ceilOf(F), PIECES.sizeOf(q.recipe).h); }
      }, g), name));
    }
    // Size to the scan (owner, 2026-11-16): where a phone's room scan found a piece of furniture under this one, its
    // measured size, in one press. The scan's piece is never placed or changed: only this piece's size is set from it.
    const under = stairs ? null : guideUnder(p);
    if (under) {
      // A DXF scan's piece has its kind and height guessed (ws_house3d_import.guess_scan_furniture): only its
      // footprint is taken, and it says so.
      const us = PIECES.sizeOf(under.recipe), row = d("div", "la3d-acts"), guessed = under.height_guessed === true;
      const b = btn(t("Size to the scan"), guessed ? t("Make it the size the phone's scan measured here: {w} × {d}. The scan has no height for it, so it keeps its own.", { w: metres(us.w), d: metres(us.d) })
        : t("Make it the size the phone's scan measured here: {w} × {d}, {h} high", { w: metres(us.w), d: metres(us.d), h: metres(us.h) }), () => sizeTo(under));
      b.setAttribute("data-la3d-scan-size", "1");
      const what = { what: low(String(under.label || t("a piece"))), w: metres(us.w), d: metres(us.d) };
      row.append(seg(b), d("span", "la3d-sub", guessed ? t("The scan found {what} here: {w} × {d}, its height guessed", what) : t("The scan found {what} here: {w} × {d}", what)));
      el.appendChild(row);
    }
    // Size to the robot map (2026-11-30): the same for a shape on the robot vacuum's map, across and deep (the robot
    // never measures a height, so the piece keeps its own).
    const rUnder = stairs ? null : guideUnder(p, "robot");
    if (rUnder) {
      const us = PIECES.sizeOf(rUnder.recipe), row = d("div", "la3d-acts");
      const b = btn(t("Size to the robovac map"), t("Make it the size the robovac's map shows here: {w} × {d}", { w: metres(us.w), d: metres(us.d) }), () => sizeTo(rUnder, "robot"));
      b.setAttribute("data-la3d-robot-size", "1");
      row.append(seg(b), d("span", "la3d-sub", t("The robovac's map shows {w} × {d} here", { w: metres(us.w), d: metres(us.d) })));
      el.appendChild(row);
    }
    // Place the scan's guess (owner, 2026-11-16): the rest of this room's furniture as the phone's scan saw it, as real
    // pieces to drag and change, in one step with one Undo. Only what no piece already stands on.
    const guess = stairs ? null : guessOf(p);
    if (guess && guess.list.length) {
      const n = guess.list.length, row = d("div", "la3d-acts");
      const b = btn(t("Place the scan's guess ({n})", { n }), tn(n, "Put the piece of furniture the phone's scan saw in {where} here, where they stood. A guess to drag and change; one Undo takes them all back", "Put the {n} pieces of furniture the phone's scan saw in {where} here, where they stood. A guess to drag and change; one Undo takes them all back", { where: guess.where }),
        () => placeGuess(guess));
      b.setAttribute("data-la3d-scan-fill", "1");
      row.append(seg(b), d("span", "la3d-sub", t("The scan saw {n} more in {where}", { n, where: guess.where })));
      el.appendChild(row);
    }
    // The builder's own settings, and its colours.
    const params = spec && Array.isArray(spec.params) ? spec.params : [];
    if (stairs) stairRows(el, p, spec);
    else {
      if (params.length) el.appendChild(d("div", "la3d-sec", t("Style")));
      for (const pr of params) el.appendChild(paramRow(p, pr));
    }
    const names = spec && Array.isArray(spec.colorNames) && spec.colorNames.length ? spec.colorNames : (p.recipe.colors || []).map((_, i) => t("Colour {n}", { n: i + 1 }));
    if (names.length) {
      const cols = d("div", "la3d-cols");
      names.forEach((nm, i) => {
        const inp = d("input");
        inp.type = "color";
        inp.value = /^#[0-9a-f]{6}$/i.test(String((p.recipe.colors || [])[i])) ? p.recipe.colors[i] : ((spec && spec.colors && spec.colors[i]) || "#9a8b78");
        const gen = `colour:${i}:${sel}:${Math.random()}`;
        inp.addEventListener("input", guard(() => edit((q) => {
          const c = Array.isArray(q.recipe.colors) ? q.recipe.colors.slice(0, 6) : [];
          while (c.length < i) c.push((spec && spec.colors && spec.colors[c.length]) || "#9a8b78");
          c[i] = inp.value.toLowerCase();
          q.recipe.colors = c;
        }, gen)));
        inp.addEventListener("change", guard(() => ctx.redraw()));
        const l = d("label");
        l.append(inp, d("span", null, nm));
        cols.appendChild(l);
      });
      el.appendChild(cols);
    }
    // Turn, floor, height. Exactly: where it stands on the plan (m), how
    // high its bottom is, which way it faces (degrees clockwise).
    el.appendChild(d("div", "la3d-sec", t("Place")));
    const xy = d("div", "la3d-xy");
    xy.append(numField("X", p.x_m, 0.01, "m", t("X on the plan"), (v) => placeAt({ x_m: v })),
              numField("Y", p.y_m, 0.01, "m", t("Y on the plan"), (v) => placeAt({ y_m: v })),
              numField(t("Height"), p.z_m || 0, 0.01, "m", t("Height above the floor"), (v) => placeAt({ z_m: v })),
              numField(t("Angle"), p.rotation || 0, 1, "°", t("Angle"), (v) => placeAt({ rotation: v })));
    el.appendChild(xy);
    const turnRow = d("div", "la3d-acts");
    turnRow.append(seg(btn("⟲ 15°", t("Turn it anticlockwise"), () => turn(-1)), btn("⟳ 15°", t("Turn it clockwise"), () => turn(1))),
                   d("span", "la3d-sub", `${Math.round(p.rotation || 0)}°`));
    el.appendChild(turnRow);
    // Up or down a whole floor: a split level is part of its floor, not a step.
    const F = floorById(p.floor_id), floors = ctx.floors().filter(G => !G.fl.parent).map(G => ({ id: G.fl.id, elev: G.fl.elev, elev0: G.fl.elev0, outdoor: G.fl.outdoor }));
    const upId = PIECES.floorStep(floors, p.floor_id, 1), downId = PIECES.floorStep(floors, p.floor_id, -1);
    const bUp = btn(t("Floor ▲"), upId ? moveIt(towards(F, floorById(upId), 1), floorById(upId).fl.name) : t("It is on the top floor"), () => toFloor(1));
    const bDown = btn(t("Floor ▼"), downId ? moveIt(towards(F, floorById(downId), -1), floorById(downId).fl.name) : t("It is on the bottom floor"), () => toFloor(-1));
    bUp.disabled = !upId; bDown.disabled = !downId;
    const floorRow = d("div", "la3d-acts");
    floorRow.append(seg(bUp, bDown), d("span", "la3d-sub", F ? t("On {floor}", { floor: F.fl.name }) : t("Its floor is gone")));
    el.appendChild(floorRow);
    if (F && !stairs) {
      // Its bottom above its floor, up to the ceiling less its own height:
      // on a shelf, on a table, on a wall.
      el.appendChild(d("div", "la3d-sec", t("Height in room")));
      const top = PIECES.zMax(ceilOf(F), S.h);
      el.appendChild(slider(t("Up"), 0, Math.max(top, 0.01), PIECES.Z_STEP_M, Math.min(p.z_m || 0, top), metres,
        (val, g) => edit((q) => { q.z_m = PIECES.clampZ(val, ceilOf(F), PIECES.sizeOf(q.recipe).h); }, g, true), t("Height in room")));
      const onFloor = btn(t("On the floor"), t("Stand it on the floor"), () => { if (edit((q) => { q.z_m = 0; }, null, true)) { ctx.hint(t("On the floor.")); sheet(); paint3d(); } });
      onFloor.disabled = !(p.z_m > 0);
      const hRow = d("div", "la3d-acts");
      hRow.append(seg(onFloor, btn(t("Stand on what's under it"), t("Onto the top of the piece under it: a lamp onto its table, a TV onto its unit"), () => standOn())));
      el.appendChild(hRow);
      // On a wall at a chosen height (its middle), its back flat against the
      // nearest wall: a TV, a picture, a shelf.
      if (!hangAt || hangAt.id !== p.id) hangAt = { id: p.id, v: mm(p.z_m > 0 ? p.z_m + S.h / 2 : PIECES.HANG_MID_M) };
      const hangIn = d("input", "la3d-fin la3d-hang");
      hangIn.type = "number"; hangIn.step = "0.01"; hangIn.min = "0"; hangIn.value = String(hangAt.v);
      hangIn.setAttribute("aria-label", t("Hang height"));
      const takeHang = () => { const v = Number(hangIn.value); if (hangIn.value.trim() !== "" && Number.isFinite(v)) hangAt = { id: p.id, v: mm(Math.max(0, v)) }; };
      hangIn.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter") { takeHang(); hang(); } });
      hangIn.addEventListener("change", guard(takeHang));
      const hangRow = d("div", "la3d-acts");
      hangRow.append(seg(btn(t("Hang on wall"), t("Its back flat on the nearest wall, its middle at this height"), () => hang())),
                     d("span", "la3d-sub", t("its middle at")), hangIn, d("span", "la3d-sub", "m"));
      el.appendChild(hangRow);
    }
    if (!(globalThis.matchMedia && globalThis.matchMedia("(pointer: coarse)").matches)) el.appendChild(d("p", "la3d-keys", t("Arrow keys move it 1 cm (Shift: 10 cm); [ and ] turn it 15° (Shift: 1°).")));
    // Copy, delete, device.
    const acts = d("div", "la3d-acts");
    acts.append(seg(btn(t("Duplicate"), t("Another one beside it"), () => duplicate()), btn(t("Delete"), t("Take it out"), () => remove(), "la3d-del")));
    if (share) acts.append(seg(btn(t("Share…"), t("Add it to the shared library"), () => openFlow("share", p))));
    el.appendChild(acts);
    el.appendChild(deviceRow(p));
    // The fit checks: warnings, never blocks.
    const warns = checksOf(p);
    if (fitHint && !warns.length) { fitHint = null; ctx.hint(t("It fits here now.")); }   // raised onto the table, say
    if (warns.length) {
      const w = d("div", "la3d-warn");
      w.setAttribute("role", "status");
      for (const x of warns) w.appendChild(d("div", null, fitText(x, nameOf)));
      el.appendChild(w);
    }
    el.classList.add("on");
    return true;
  }
  // ── floors and walls (live_aboard_finish.js) ─────────────────────────────
  const MATERIAL_WORDS = { wood: () => t("Wood"), light_wood: () => t("Light wood"), tile: () => t("Tile"), stone: () => t("Stone"),
                           carpet: () => t("Carpet"), concrete: () => t("Concrete") };
  /** The room a selection names, as drawn now, with its floor; null once it is gone. */
  function roomOf(s){
    const F = s && floorById(s.fid), r = F ? F.rooms.find(q => q.name === s.name) : null;
    return r ? { F, r } : null;
  }
  /** The room whose floor is under (x, y) on screen, when nothing is in front of it: {F, room}, or null. */
  function roomAt(x, y){
    const r = rayAt(x, y);
    if (!r) return null;
    const occ = [];
    for (const F of ctx.floors()) if (F.group.visible) { if (F.tiles) occ.push(F.tiles); if (F.solid) occ.push(F.solid); }
    const hit = occ.length ? r.intersectObjects(occ, false)[0] : null;
    const F = hit && ctx.floors().find(G => G.tiles === hit.object);
    const room = F ? ctx.HOUSE.roomAt(F.rooms, hit.point.x, hit.point.z) : null;
    return room ? { F, room } : null;
  }
  function openRoom(F, room){
    roomSel = { fid: F.fl.id, name: room.name }; floorsAsk = null;
    if (wallMark && (wallMark.fid !== roomSel.fid || wallMark.name !== roomSel.name)) wallMark = null;
    sheet(); paint3d(); ctx.paintEditor();
  }
  function closeRoom(){ roomSel = null; wallMark = null; eachWall = false; sheet(); paint3d(); ctx.paintEditor(); }
  /** One change to the floors and walls, one Undo: fn(rooms, floors) on the draft, then empty entries tidied away. */
  function finishEdit(fn, word){
    const ok = ctx.change((c) => {
      c.rooms = c.rooms || {}; c.floors = c.floors || {};
      fn(c.rooms, c.floors);
      for (const [k, e] of Object.entries(c.rooms)) {
        if (e && e.walls && !Object.keys(e.walls).length) delete e.walls;
        if (!e || !Object.keys(e).length) delete c.rooms[k];
      }
    });
    if (ok) { if (word) tele(word); ctx.redraw(); ctx.hint(t("Changed. Nothing is kept until Save.")); }
    sheet();
    return ok;
  }
  /** A colour box and its "As drawn" button: `now` the colour chosen (null: none, `shown` drawn), set(colour | null). */
  function colourRow(label, now, shown, set, name){
    const inp = d("input");
    inp.type = "color"; inp.value = now || shown;
    inp.setAttribute("aria-label", name || label);
    inp.addEventListener("change", guard(() => set(inp.value.toLowerCase())));
    const back = btn(t("As drawn"), t("Back to the colour it had"), () => set(null));
    back.disabled = !now;
    const r = d("div", "la3d-cols");
    const l = d("label");
    l.append(inp, d("span", null, label));
    r.append(l, seg(back));
    return r;
  }
  function roomSheet(el){
    const got = roomOf(roomSel);
    if (!got) { roomSel = null; wallMark = null; el.innerHTML = ""; el.classList.remove("on", "fur"); return false; }
    const { F, r } = got, FIN = ctx.FIN, c = cur() || {}, name = r.name;
    const e = (c.rooms && c.rooms[name]) || {}, fid = ctx.HOUSE.wholeFloorId(F.fl.id), out = (c.floors && c.floors[fid]) || {};
    const WALL = ctx.HOUSE.WALL_COLOURS || { ext: "#d6cfc2", int: "#ebe6dd" };
    el.innerHTML = "";
    el.classList.add("fur");
    const h = d("h4");
    h.append(d("span", null, t("{room}: floor and walls", { room: name })), btn("✕", t("Close"), () => closeRoom(), "la3d-x"));
    el.appendChild(h);
    el.appendChild(d("p", "la3d-sub", t("They show in the Classic and Studio looks, and the Atlas's look with Showcase off. A Showcase theme keeps its own look.")));
    // The floor: as drawn (the room's colour), or a material.
    el.appendChild(d("div", "la3d-sec", t("Floor")));
    const pick = d("select", "la3d-fin");
    pick.setAttribute("aria-label", t("Floor"));
    const opt = (v, text) => { const o = d("option", null, text); o.value = v; pick.appendChild(o); };
    opt("", t("As drawn (the room's colour)"));
    for (const m of FIN.FLOOR_MATERIALS) opt(m, MATERIAL_WORDS[m]());
    pick.value = typeof e.floor === "string" && FIN.FLOOR_MATERIALS.includes(e.floor) ? e.floor : "";
    pick.addEventListener("change", guard(() => {
      const v = pick.value;
      finishEdit((rooms) => { const q = { ...(rooms[name] || {}) }; if (v) q.floor = v; else delete q.floor; rooms[name] = q; }, v ? `house3d_finish:floor:${v}` : null);
    }));
    el.appendChild(pick);
    // Its own colour (with a material, instead of the material's), and both read off a photo of the floor by the
    // AI Task chosen in Settings → AI (house3d_from_photo, target floor): whatever AI the house has, local or not.
    el.appendChild(colourRow(t("Its colour"), e.floor_colour || null, e.floor && FIN.MATERIALS[e.floor] ? FIN.MATERIALS[e.floor].base : "#8b8274",
      (v) => finishEdit((rooms) => { const q = { ...(rooms[name] || {}) }; if (v) q.floor_colour = v; else delete q.floor_colour; rooms[name] = q; }, null),
      t("The floor's own colour")));
    const shot = d("input");
    shot.type = "file"; shot.accept = "image/*"; shot.hidden = true;
    shot.addEventListener("change", guard(() => { const f = shot.files && shot.files[0]; shot.value = ""; if (f) floorFromPhoto(name, f); }));
    const fb = btn(t("Read the floor from a photo"), t("Take or pick a photo of this room's floor: the AI chosen in Settings → AI says what it is and its colour"), () => shot.click());
    fb.setAttribute("data-la3d-floor-photo", "1");
    const fr = d("div", "la3d-acts");
    fr.append(seg(fb), shot);
    el.appendChild(fr);
    if (!r.outdoor) {
      // Its walls inside, and one wall a colour of its own.
      el.appendChild(d("div", "la3d-sec", t("Walls")));
      el.appendChild(colourRow(t("Its walls"), e.wall || null, WALL.int, (v) => finishEdit((rooms) => {
        const q = { ...(rooms[name] || {}) }; if (v) q.wall = v; else delete q.wall; rooms[name] = q;
      }, v ? "house3d_finish:wall" : null), t("The colour of its walls")));
      const edges = FIN.roomEdges(r.pts).filter(w => w.len >= 0.05);
      const own = e.walls || {};
      const n = Object.keys(own).length;
      const each = btn(eachWall ? t("One wall a colour of its own ▴") : t("One wall a colour of its own ▾"), t("List its walls, each with a colour"),
        () => { eachWall = !eachWall; if (!eachWall) wallMark = null; sheet(); paint3d(); });
      const eachRow = d("div", "la3d-acts");
      eachRow.append(seg(each), d("span", "la3d-sub", n ? tn(n, "{n} wall has its own", "{n} walls have their own") : ""));
      el.appendChild(eachRow);
      if (eachWall) {
        for (const w of edges) {
          const k = String(w.i);
          const row = colourRow(t("Wall {n}, {len}", { n: w.i + 1, len: metres(w.len) }), own[k] || null, e.wall || WALL.int, (v) => finishEdit((rooms) => {
            const q = { ...(rooms[name] || {}) }, ws = { ...(q.walls || {}) };
            if (v) ws[k] = v; else delete ws[k];
            q.walls = ws; rooms[name] = q;
          }, v ? "house3d_finish:one_wall" : null));
          row.setAttribute("data-la3d-wall", k);
          const mark = () => { wallMark = { fid: F.fl.id, name, i: w.i }; paint3d(); };
          for (const ev of ["pointerenter", "focusin"]) row.addEventListener(ev, guard(mark));
          el.appendChild(row);
        }
      }
      // The floor's outside walls (every room on it).
      el.appendChild(d("div", "la3d-sec", t("Outside walls")));
      el.appendChild(colourRow(t("On {floor}", { floor: F.fl.name || F.fl.id }), out.outside || null, WALL.ext, (v) => finishEdit((rooms, floors) => {
        if (v) floors[fid] = { outside: v }; else delete floors[fid];
      }, v ? "house3d_finish:outside" : null), t("The colour of the outside walls on {floor}", { floor: F.fl.name || F.fl.id })));
    }
    el.classList.add("on");
    return true;
  }
  /** A photo of a room's floor read by the house's AI Task (house3d_from_photo, target "floor"): its material and
   *  colour into the draft as one step. The photo is made small first and kept nowhere. */
  async function floorFromPhoto(name, file){
    const host = ctx.host() || {}, call = typeof host.callWS === "function" ? host.callWS : null;
    if (!call) { ctx.hint(t("No connection to Home Assistant."), true); return; }
    ctx.hint(t("Reading the floor in the photo…"));
    let r = null;
    try {
      const PH = await modOf("live_aboard_photo.js");
      if (!PH) throw new Error(t("The photo could not be read."));
      const small = await PH.shrinkPhoto(file);
      r = await call({ type: "padspan_ha/house3d_from_photo", target: "floor", photo: small.b64 });
    } catch (e) {
      ctx.hint(String((e && (e.message || e.code)) || t("The photo could not be read.")), true);
      return;
    }
    if (!r || !r.ok || !FIN_FLOORS().includes(r.floor)) { ctx.hint((r && r.message) || t("The AI could not tell what the floor is. Try a photo with more of the floor in it."), true); return; }
    const ok = finishEdit((rooms) => {
      const q = { ...(rooms[name] || {}), floor: r.floor };
      if (r.colour) q.floor_colour = r.colour; else delete q.floor_colour;
      rooms[name] = q;
    }, `house3d_finish:floor:${r.floor}`);
    if (!ok) { ctx.hint(t("Nothing was changed: the editor was closed or saved meanwhile."), true); return; }
    tele("house3d_finish:photo");
    ctx.hint(t("Read as {what}: {material}{colour}. Undo puts it back; nothing is kept until Save.", { what: r.what || MATERIAL_WORDS[r.floor](),
      material: MATERIAL_WORDS[r.floor](), colour: r.colour ? `, ${r.colour}` : "" }));
  }
  const FIN_FLOORS = () => (ctx.FIN && ctx.FIN.FLOOR_MATERIALS) || [];
  /** The wall a row points at, outlined on its floor while no piece is picked. */
  function markWall(){
    const got = !sel && wallMark && eachWall && ctx.active() && ctx.FIN ? roomOf(wallMark) : null;
    const w = got ? ctx.FIN.roomEdges(got.r.pts)[wallMark.i] : null;
    if (!w) return false;
    const F = got.F;
    if (outline.parent !== F.group) { if (outline.parent) outline.parent.remove(outline); F.group.add(outline); }
    outline.position.set((w.a[0] + w.b[0]) / 2, F.fl.elev, (w.a[1] + w.b[1]) / 2);
    outline.rotation.set(0, ctx.HOUSE.yawOf([w.b[0] - w.a[0], w.b[1] - w.a[1]]), 0);
    outline.scale.set(w.len + 0.04, Math.max(0.1, F.fl.h - ctx.HOUSE.SLAB_T), 0.3);
    outlineMat.color.set(COL.gap);
    outline.visible = true;
    return true;
  }

  // ── stairs ──────────────────────────────────────────────────────────────
  /** The floors a flight on `fid` may go up to, and where this one goes. */
  const floorList = () => ctx.floors().map(G => ({ id: G.fl.id, elev: G.fl.elev, elev0: G.fl.elev0, h: G.fl.h, outdoor: G.fl.outdoor, name: G.fl.name,
                                                   parent: G.fl.parent, areas: G.fl.areas }));
  const reachOf = (q) => ctx.STOREY.stairReach(q.floor_id, q.recipe && q.recipe.params && q.recipe.params.to_floor, floorList(),
                                                ctx.STOREY.footprint ? ctx.STOREY.footprint(q) : null);
  /** Stairs go up to the floor named, or the next one up (kept named, so a
   *  floor added later in between changes nothing), and their height is
   *  the gap: `moved` (a floor ▲ / ▼) picks the next one up from the new floor. */
  function stairFix(q, moved = false){
    if (!ctx.STOREY || !ctx.STOREY.isStairs(q)) return;
    const params = { ...(q.recipe.params || {}) };
    if (moved) delete params.to_floor;
    q.recipe.params = params;
    const r = reachOf(q);
    // Kept as a whole floor: a split level is drawn, never stored (stairReach finds it again).
    if (r.to) q.recipe.params.to_floor = r.to.parent || r.to.id; else delete q.recipe.params.to_floor;
    q.recipe.height_m = r.rise;
    q.z_m = 0;
  }
  /** Stairs' own checks, warnings like every fit check: no floor above to
   *  go up to, or a top that lands in no room on the floor reached. */
  function stairChecks(p){
    const B = FURN();
    if (!ctx.STOREY || !ctx.STOREY.isStairs(p) || !B || typeof B.stairFlights !== "function") return [];
    const r = reachOf(p);
    // The one rule the opt-in report counts too (PIECES.stairOutcome).
    const out = PIECES.stairOutcome(p, r, ctx.floors().map(G => ({ elev: G.fl.elev, outdoor: G.fl.outdoor, rooms: G.rooms })), B, ctx.HOUSE.inPoly);
    if (out === "nofloor") return [{ kind: "nofloor" }];
    return out === "landing" ? [{ kind: "landing", floor: r.to.name || null }] : [];
  }
  /** The stairs' panel: the shape (straight, L, U, two or three landings),
   *  which way they turn, closed, open, treads only or floating, the rail, the floor
   *  they go up to. */
  function stairRows(el, p, spec){
    el.appendChild(d("div", "la3d-sec", t("Stairs")));
    if (p.plan_ai && p.plan_ai.session) {
      const kept = num(p.plan_ai.at) !== null ? new Date(p.plan_ai.at * 1000).toLocaleDateString() : "";
      el.appendChild(d("p", "la3d-sub", kept ? t("From the plan, read by the AI (experimental), kept {when}. Edit → Plans or Settings → AI undoes that session.", { when: kept }) : t("From the plan, read by the AI (experimental). Edit → Plans or Settings → AI undoes that session.")));
    }
    const params = p.recipe.params || {}, r = reachOf(p);
    const shapeP = spec && Array.isArray(spec.params) ? spec.params.find(x => x.key === "shape") : null;
    const set = (patch) => {
      if (!edit((q) => {
        q.recipe.params = { ...(q.recipe.params || {}), ...patch };
        const sz = patch.shape && shapeP && shapeP.sizes ? shapeP.sizes[patch.shape] : null;
        if (sz) for (const k of ["width_m", "depth_m"]) if (num(sz[k]) !== null) q.recipe[k] = sz[k];
        tidyRecipe(q);
        stairFix(q);
      })) return;
      ctx.redraw(); sheet();
    };
    const pick = (label, key, opts, cur) => {
      const s2 = d("span", "lv-zoomseg");
      for (const [v, text] of opts) {
        const b = btn(text, `${label}: ${text}`, () => set({ [key]: v }));
        b.setAttribute("aria-pressed", String(cur === v));
        s2.appendChild(b);
      }
      const r2 = d("div", "la3d-acts");
      r2.append(d("span", "la3d-sub", label), s2);
      el.appendChild(r2);
    };
    const shape = ["straight", "l", "u", "l2", "l3"].includes(params.shape) ? params.shape : "straight";
    pick(t("Shape"), "shape", [["straight", t("Straight")], ["l", "L"], ["u", "U"], ["l2", "2 landings"], ["l3", "3 landings"]], shape);
    if (shape !== "straight") pick(t("Turns"), "turn", [["left", t("Left")], ["right", t("Right")]], params.turn === "right" ? "right" : "left");
    pick(t("Style"), "style", [["closed", t("Closed")], ["open", t("Open")], ["treads", t("Treads only")], ["floating", t("Floating")]],
      ["closed", "open", "treads", "floating"].includes(params.style) ? params.style : "closed");
    // The rail: none until one is chosen (2026-11-02); for a straight flight
    // its sides are left and right as you go up (inner = left); for a turn,
    // the inside is the well. Auto, what every stair had before, is stamped
    // away on read with the rail it drew; a piece that has not been through
    // the server yet (a library item, say) still shows it, to be kept or
    // changed. Then its style: a balustrade, topless (the spindles and
    // posts, no top rail) or a single bar (nothing under it).
    const railNow = ["both", "inner", "outer", "none"].includes(params.rail) ? params.rail : params.rail === "auto" ? "auto" : "none";
    const legacy = railNow === "auto" ? [["auto", t("Auto (as before)")]] : [];
    pick(t("Rail"), "rail", shape === "straight"
      ? [["none", t("None")], ["both", t("Both")], ["inner", t("Left")], ["outer", t("Right")], ...legacy]
      : [["none", t("None")], ["both", t("Both")], ["inner", t("Inside")], ["outer", t("Outside")], ...legacy], railNow);
    if (railNow !== "none") pick(t("Rail style"), "rail_style", [["balustrade", t("Balustrade")], ["topless", t("Topless")], ["single_bar", t("Single bar")]],
      ["balustrade", "topless", "single_bar"].includes(params.rail_style) ? params.rail_style : "balustrade");
    // Whole floors above, and with a split level on its own floor, a few
    // steps within that floor (up out of a sunken room, or up to a raised one).
    const from = r.from ? r.from.elev : null, fl = floorList(), whole = r.from ? (r.from.parent || r.from.id) : null;
    const ups = fl.filter(f => !f.outdoor && !f.parent && from !== null && f.elev > from + 0.05)
      .map(f => [f.id, f.id === whole ? t("A few steps, on {floor}", { floor: f.name }) : f.name]);
    if (whole && !ups.some(([id]) => id === whole) && fl.some(f => f.parent === whole)) {
      const W = fl.find(f => f.id === whole);
      ups.unshift([whole, t("A few steps, on {floor}", { floor: (W && W.name) || whole })]);
    }
    if (ups.length > 1) {
      const sel2 = d("select", "la3d-fin");
      for (const [id, text] of ups) { const o = d("option", null, text); o.value = id; sel2.appendChild(o); }
      sel2.value = r.to ? (r.to.parent || r.to.id) : ups[0][0];
      sel2.addEventListener("change", guard(() => set({ to_floor: sel2.value })));
      el.appendChild(row(t("Up to"), sel2));
    }
    el.appendChild(d("p", "la3d-sub", r.to ? t("Up {rise} to {floor}: always as high as the floor it reaches.", { rise: metres(r.rise), floor: r.to.name || r.to.id })
      : t("There is no floor above: it goes up as high as its own floor.")));
  }
  /** A piece turned square to the walls of the room it stands in, when it is
   *  within a few degrees of them (PIECES.squareRot). */
  function squareInRoom(p){
    const F = floorById(p.floor_id);
    const room = F && F.rooms.find(r => !r.outdoor && Array.isArray(r.pts) && r.pts.length >= 3 && ctx.HOUSE.inPoly(num(p.x_m) ?? 0, num(p.y_m) ?? 0, r.pts));
    if (room && typeof PIECES.squareRot === "function") p.rotation = PIECES.squareRot(p.rotation, room.pts);
  }
  /** The flights stair rooms would hold: each indoor room named like a
   *  staircase (PIECES.STAIR_ROOM), with a floor above it and no stairs in
   *  it yet. [{room, piece}] */
  function stairGuesses(){
    const B = FURN(), c = cur();
    if (!B || !ctx.STOREY || typeof PIECES.stairForRoom !== "function") return [];
    const have = Object.values((c && c.pieces) || {}).filter(q => ctx.STOREY.isStairs(q));
    const out = [];
    for (const F of ctx.floors()) {
      if (F.fl.outdoor) continue;
      for (const r of F.rooms) {
        if (r.outdoor || !Array.isArray(r.pts) || r.pts.length < 3 || !PIECES.STAIR_ROOM.test(String(r.name || ""))) continue;
        if (have.some(q => q.floor_id === F.fl.id && ctx.HOUSE.inPoly(num(q.x_m) ?? 0, num(q.y_m) ?? 0, r.pts))) continue;
        const reach = ctx.STOREY.stairReach(F.fl.id, null, floorList());
        if (!reach.to) continue;                                     // the top floor: nowhere to go up to
        const g = PIECES.stairForRoom(r, reach.rise);
        if (!g) continue;
        const base = recipeFor("stairs");
        const recipe = { ...base, params: { ...(base.params || {}), ...g.params }, width_m: g.width_m, depth_m: g.depth_m, height_m: reach.rise };
        const piece = PIECES.makePiece(recipe, F.fl.parent || F.fl.id, { x: g.x_m, y: g.y_m, rotation: g.rotation }, "build");
        // Saved on the piece in English: setup_checks.py counts a stair room's guess by "Stairs (" (as PIECE_LABEL in live_aboard_plans.js).
        piece.label = `Stairs (${r.name})`;
        out.push({ room: r.name, piece });
      }
    }
    return out;
  }
  /** Settings → AI: each placed floor plan read by the AI Task for its
   *  stairs (ws_house3d_stairs.py: the server reads and sends the plan), put on the
   *  floor it climbs from (an upper plan's DOWN flight belongs to the floor
   *  below), finds of one staircase on two plans kept once, none where stairs
   *  already stand. Added unsaved, squared to their rooms. */
  let reading = false;
  async function readPlanStairs(){
    if (reading) return;
    const host = ctx.host() || {}, call = typeof host.callWS === "function" ? host.callWS : null;
    if (!call || !ctx.STOREY) return;
    reading = true;
    try {
      const pl = await call({ type: "padspan_ha/house3d_stairs_plans" });
      if (pl && pl.ai_ready === false) { ctx.hint(String(pl.message || t("Pick an AI Task in Settings → AI first.")), true); return; }
      const floors = floorList(), canon = (fid) => (ctx.canon ? ctx.canon(fid) : String(fid));
      const plans = (Array.isArray(pl && pl.plans) ? pl.plans : []).filter(m => floors.some(f => f.id === canon(m.floor_id) && !f.outdoor));
      if (!plans.length) { ctx.hint(t("No placed floor plans to read: add one in Mapping first."), true); return; }
      const found = [];
      let i = 0, failed = 0, byBackup = false;
      for (const m of plans) {
        ctx.hint(t("Reading the stairs off {plan} ({i} of {n})… a local AI can take a minute.", { plan: m.name || t("a plan"), i: ++i, n: plans.length }));
        try {
          const r = await call({ type: "padspan_ha/house3d_stairs_read", map_id: m.map_id });
          if (r && r.ok) {
            for (const st of r.stairs || []) found.push({ ...st, plan: canon(m.floor_id) });
            if (r.by_backup) byBackup = true;
          } else failed++;
        } catch (e) {
          failed++;
          if (e && (e.code === "ai_plans_off" || e.code === "ai_stairs_off" || e.code === "no_ai_task")) { ctx.hint(String(e.message || e.code), true); return; }
        }
      }
      // Where each one goes: the floor it climbs from.
      const c = cur(), have = Object.values((c && c.pieces) || {}).filter(q => ctx.STOREY.isStairs(q));
      const placed = [];
      for (const st of found) {
        const top = !ctx.STOREY.stairReach(st.plan, null, floors).to;
        const fid = st.says === "DOWN" || top ? PIECES.floorStep(floors, st.plan, -1) : st.plan;
        if (!fid || floors.find(f => f.id === fid && f.outdoor)) continue;
        const near = (q) => q.fid === fid && Math.hypot(q.x - st.x_m, q.y - st.y_m) < 2.5;
        if (have.some(q => q.floor_id === fid && Math.hypot((num(q.x_m) ?? 0) - st.x_m, (num(q.y_m) ?? 0) - st.y_m) < 1.5)) continue;
        const twin = placed.find(near);
        // The same staircase on two plans: the one read where it climbs from wins.
        if (twin) { if (twin.st.plan !== fid && st.plan === fid) Object.assign(twin, { st, x: st.x_m, y: st.y_m }); continue; }
        placed.push({ fid, st, x: st.x_m, y: st.y_m });
      }
      if (!placed.length) {
        ctx.hint(failed === plans.length ? t("The AI couldn't read the plans. Try again, or place the stairs with Build → Stairs.")
          : t("No stairs found on the plans (or they're already here). Place them with Build → Stairs."), failed === plans.length);
        return;
      }
      const base = recipeFor("stairs");
      add(placed.map(({ fid, st }) => {
        const recipe = { ...base, params: { ...(base.params || {}), shape: st.shape, style: "closed", rail: "none" },
                         width_m: st.width_m, depth_m: st.depth_m };
        const piece = PIECES.makePiece(recipe, fid, { x: st.x_m, y: st.y_m, rotation: st.rotation }, "build");
        // Saved in English: plan_ai.py (AI_LABELS) and setup_checks.py tell the AI's stairs from hand-placed ones by this label.
        piece.label = st.sure_up ? "Stairs (AI first guess)" : "Stairs (AI first guess, check which way is up)";
        return { piece, square: true };
      }), null, tn(placed.length, "The AI found {n} staircase on your plans: a first guess, so check where they stand, their shape and which way is up", "The AI found {n} staircases on your plans: a first guess, so check where they stand, their shape and which way is up") +
        // Tested on real plans (0.38.189): a small local model finds most, but their shape and way up often wrong.
        (byBackup ? ". " + t("Read by the backup AI task") : "") +
        (pl && pl.local === true ? ". " + t("Your AI runs on your own computer: a small model like that finds most staircases but often gets their shape and which way is up wrong. A cloud AI Task (Settings → AI) reads plans better.") : ""));
    } catch (e) {
      ctx.hint(t("Couldn't read the plans: {why}", { why: String((e && (e.message || e.code)) || e) }), true);
    } finally { reading = false; }
  }
  function tidyRecipe(q){
    const B = FURN();
    if (B && typeof B.clampRecipe === "function") { try { q.recipe = B.clampRecipe(q.recipe); } catch (_) { /* kept as it is */ } }
    inRange(q.recipe);
  }
  function paramRow(p, pr){
    const v = p.recipe.params && pr.key in p.recipe.params ? p.recipe.params[pr.key] : pr.def;
    // A setting may bring its own size (a sofa's seats its width, a bed's size
    // all three): the builder says so in `sizes`.
    const set = (val, g = null) => edit((q) => {
      const was = (q.recipe.params || {})[pr.key];
      q.recipe.params = { ...(q.recipe.params || {}), [pr.key]: val };
      // Not while a sofa is a sectional: its Width × Depth is its whole footprint, which a straight sofa's seats would
      // undo; and an L turned the other way keeps its size.
      const sec = q.recipe.params.sectional, keep = (pr.key !== "sectional" && typeof sec === "string" && sec !== "straight")
        || (pr.key === "sectional" && /^l_/.test(String(was)) && /^l_/.test(String(val)));
      const s = !keep && pr.sizes && pr.sizes[val];
      if (s && typeof s === "object") for (const k of ["width_m", "depth_m", "height_m"]) if (num(s[k]) !== null) q.recipe[k] = s[k];
      tidyRecipe(q);
      const F = floorById(q.floor_id);
      if (F) q.z_m = PIECES.clampZ(q.z_m, ceilOf(F), PIECES.sizeOf(q.recipe).h);
    }, g);
    if (pr.type === "bool") {
      const cb = d("input");
      cb.type = "checkbox"; cb.checked = !!v;
      cb.addEventListener("change", guard(() => { set(cb.checked); ctx.redraw(); }));
      return row(pr.label || pr.key, cb);
    }
    if (pr.type === "choice") {
      const s = d("select", "la3d-fin");
      for (const c of pr.choices || []) {
        const [val, label] = Array.isArray(c) ? [c[0], c[1] ?? c[0]] : c && typeof c === "object" ? [c.value, c.label ?? c.value] : [c, c];
        const o = d("option", null, String(label));
        o.value = String(val);
        s.appendChild(o);
      }
      s.value = String(v);
      s.addEventListener("change", guard(() => { set(s.value); ctx.redraw(); }));
      return row(pr.label || pr.key, s);
    }
    const lo = num(pr.min) ?? 0, hi = num(pr.max) ?? Math.max(1, num(v) ?? 1), st = num(pr.step) ?? (pr.type === "int" ? 1 : 0.01);
    const fmt = (x) => (pr.type === "int" ? String(Math.round(x)) : String(Math.round(x * 100) / 100));
    return slider(pr.label || pr.key, lo, hi, st, num(v) ?? lo, fmt, (val, g) => set(pr.type === "int" ? Math.round(val) : val, g));
  }
  function deviceRow(p){
    const box = d("div");
    box.appendChild(d("div", "la3d-sec", t("Device")));
    if (p.entity_id) {
      const host = ctx.host() || {}, st = host.states && host.states[p.entity_id];
      const nm = (st && st.attributes && st.attributes.friendly_name) || p.entity_id;
      const r = d("div", "la3d-acts");
      r.append(d("span", "la3d-sub", st ? t("This is {name}", { name: nm }) : t("This is {name} (not found now)", { name: nm })),
               seg(btn(t("Unlink"), t("It is just furniture again"), () => { edit((q) => { q.entity_id = null; q.entity_reg_id = null; }); ctx.hint(t("Unlinked.")); sheet(); })));
      box.appendChild(r);
      // A Zigbee device's duplicate copy (host.twins, zigbee_twins.js): said, with the kept one a tap away.
      const was = p.entity_id, send = typeof host.callWS === "function" ? (type, data) => host.callWS({ type, ...data }) : null;
      const twin = host.twins && host.twins.duplicateWarningEl(p.entity_id, host.settings, host.states, (use) => {
        link(use);
        if (send) host.twins.useTwin(send, was, use).catch(() => {});     // and everywhere else PadSpan keeps it
      });
      if (twin) box.appendChild(twin);
      return box;
    }
    if (!picker) {
      box.appendChild(seg(btn(t("This is a device…"), t("Link it to a light, a TV, a fan…"), () => { picker = { q: "" }; sheet(); })));
      return box;
    }
    const q = d("input", "la3d-fin");
    q.type = "search"; q.placeholder = t("Find a light, a TV, a fan…"); q.value = picker.q;
    q.addEventListener("keydown", (e) => e.stopPropagation());
    const list = d("div", "la3d-ents");
    const fill = () => {
      list.innerHTML = "";
      for (const e of deviceList(picker.q).slice(0, 60)) {
        const b = btn("", t("Link it to {name}", { name: e.name }), () => link(e.eid));
        b.textContent = e.name;
        b.appendChild(d("small", null, e.eid));
        list.appendChild(b);
      }
      if (!list.childNodes.length) list.appendChild(d("div", "la3d-sub", t("Nothing matches.")));
    };
    q.addEventListener("input", guard(() => { picker.q = q.value; fill(); }));
    fill();
    box.append(q, list, seg(btn(t("Cancel"), t("Leave it unlinked"), () => { picker = null; sheet(); })));
    return box;
  }
  function deviceList(query){
    const host = ctx.host() || {}, states = host.states || {}, s = String(query || "").trim().toLowerCase();
    const p = sel && pieceOf(sel), F = FURN(), def = p && F && F.FURNITURE ? F.FURNITURE[p.recipe.kind] : null;
    const doms = def && SENSOR_LIVE.includes(def.live) ? DEVICE_DOMAINS.concat(SENSOR_DOMAINS) : DEVICE_DOMAINS;
    const out = [];
    for (const eid of Object.keys(states)) {
      if (!doms.includes(eid.split(".")[0])) continue;
      if (host.twins && host.twins.duplicateOf(eid, host.settings)) continue;     // a Zigbee device's duplicate copy
      const name = (states[eid].attributes && states[eid].attributes.friendly_name) || eid;
      if (s && !name.toLowerCase().includes(s) && !eid.includes(s)) continue;
      out.push({ eid, name });
    }
    return out.sort((a, b) => a.name.localeCompare(b.name));
  }
  async function link(eid){
    const host = ctx.host() || {}, id = sel;
    let reg = (host.entities && host.entities[eid] && host.entities[eid].id) || null;
    if (!reg && typeof host.callWS === "function") {
      try { const r = await host.callWS({ type: "config/entity_registry/get", entity_id: eid }); reg = (r && r.id) || null; } catch (_) { reg = null; }
    }
    if (sel !== id) return;
    picker = null;
    if (edit((q) => { q.entity_id = eid; q.entity_reg_id = typeof reg === "string" && /^[A-Za-z0-9_.:-]{1,64}$/.test(reg) ? reg : null; })) ctx.hint(t("Linked: it is that device now."));
    sheet();
  }
  function turn(dir){
    if (edit((q) => { q.rotation = PIECES.turned(q.rotation, dir); }, null, true)) { sheet(); paint3d(); }
  }
  /** A typed value: a box in the panel whose change (Enter, or leaving it)
   *  sets it, one Undo; a blank or a word puts the box back. */
  function numField(label, value, step, unit, name, apply){
    const inp = d("input", "la3d-fin");
    inp.type = "number"; inp.step = String(step); inp.value = String(mm(num(value) ?? 0));
    inp.setAttribute("aria-label", name);
    inp.addEventListener("keydown", (e) => { e.stopPropagation(); if (e.key === "Enter" && inp.blur) inp.blur(); });
    inp.addEventListener("change", guard(() => {
      const v = Number(inp.value);
      if (inp.value.trim() === "" || !Number.isFinite(v)) { sheet(); return; }
      apply(v);
    }));
    const l = d("label", "la3d-fld");
    l.append(d("span", null, label), inp, d("small", null, unit));
    return l;
  }
  /** Typed X, Y, Height or Angle: there exactly (x and y in the server's
   *  range, the height under its floor's ceiling, the angle any angle). */
  function placeAt(ch){
    const p = sel && pieceOf(sel), F = p && floorById(p.floor_id);
    if (!p) return;
    const lim = (v) => mm(Math.max(-PIECES.COORD_MAX_M, Math.min(PIECES.COORD_MAX_M, v)));
    edit((q) => {
      if ("x_m" in ch) q.x_m = lim(ch.x_m);
      if ("y_m" in ch) q.y_m = lim(ch.y_m);
      if ("z_m" in ch) q.z_m = F ? PIECES.clampZ(ch.z_m, ceilOf(F), PIECES.sizeOf(q.recipe).h) : mm(Math.max(0, ch.z_m));
      if ("rotation" in ch) q.rotation = PIECES.normRot(ch.rotation);
    }, null, true);
    if ("x_m" in ch || "y_m" in ch) measure = true;
    sheet(); paint3d();
  }
  /** One run of keys on one piece is one Undo (a pause starts another). */
  function burstGroup(kind){
    const t = Date.now();
    if (!burst || burst.id !== sel || burst.kind !== kind || t - burst.t > 1500) burst = { id: sel, kind, g: `${kind}:${sel}:${t}` };
    burst.t = t;
    return burst.g;
  }
  /** The screen's right on the plan, in the view last pressed (the plan's
   *  own right before any press). */
  function rightOnPlan(){
    if (!lastCam) return [1, 0];
    lastCam.updateMatrixWorld();
    const v = new THREE.Vector3().setFromMatrixColumn(lastCam.matrixWorld, 0);
    return Math.hypot(v.x, v.z) > 1e-6 ? [v.x, v.z] : [1, 0];
  }
  /** An arrow key: 1 cm (Shift: 10 cm) the way the view is seen. */
  function nudge(key, big){
    const step = PIECES.arrowStep(key, rightOnPlan(), PIECES.NUDGE_M[big ? 1 : 0]);
    if (!step || !sel) return;
    if (!edit((q) => { q.x_m = mm((num(q.x_m) ?? 0) + step[0]); q.y_m = mm((num(q.y_m) ?? 0) + step[1]); }, burstGroup("nudge"), true)) return;
    measure = true;
    ctx.hint(big ? t("Moved 10 cm.") : t("Moved 1 cm."));
    sheet(); paint3d();
  }
  /** [ or ]: onto the next 15° that way, or (Shift) 1°. */
  function turnKey(dir, fine){
    if (edit((q) => { q.rotation = fine ? PIECES.turnedBy(q.rotation, dir * PIECES.FINE_TURN) : PIECES.turned(q.rotation, dir); }, burstGroup("turn"), true)) { sheet(); paint3d(); }
  }
  /** Keys while a piece is picked in Furnish, never while typing in a box. */
  const onKey = guard((e) => {
    if (!shownNow || !sel || !ctx.active() || gesture || flowEl || e.defaultPrevented || e.ctrlKey || e.metaKey || e.altKey) return;
    const t = (typeof e.composedPath === "function" && e.composedPath()[0]) || e.target;
    if (t && (/^(input|textarea|select)$/i.test(String(t.tagName || t.localName || "")) || t.isContentEditable)) return;
    if (root.isConnected === false) return;
    const k = e.key;
    if (ARROWS.includes(k)) { e.preventDefault(); nudge(k, !!e.shiftKey); }
    else if (k === "[" || k === "{" || e.code === "BracketLeft") { e.preventDefault(); turnKey(-1, !!e.shiftKey); }
    else if (k === "]" || k === "}" || e.code === "BracketRight") { e.preventDefault(); turnKey(1, !!e.shiftKey); }
  });
  let keysOn = false;
  function keys(on){
    if (on === keysOn || typeof document === "undefined") return;
    keysOn = on;
    if (on) document.addEventListener("keydown", onKey); else document.removeEventListener("keydown", onKey);
  }
  /** Stand on what's under it: onto the top of the piece its middle is over. */
  function standOn(){
    const p = sel && pieceOf(sel), F = p && floorById(p.floor_id);
    if (!p || !F) return;
    const r = PIECES.standOn(p, sceneOf(p).others), z = PIECES.clampZ(r.z_m, ceilOf(F), PIECES.sizeOf(p.recipe).h);
    edit((q) => { q.z_m = z; }, null, true);
    ctx.hint(r.on ? (z < r.z_m ? t("On the {what}, as high as the ceiling lets it.", { what: nameOf(r.on) }) : t("On the {what}.", { what: nameOf(r.on) })) : t("On the floor: nothing is under it."));
    sheet(); paint3d();
  }
  /** Hang on wall at the height asked: its back on the nearest wall, facing out. */
  function hang(){
    const p = sel && pieceOf(sel), F = p && floorById(p.floor_id);
    if (!p || !F) return;
    const mid = hangAt && hangAt.id === p.id ? hangAt.v : PIECES.HANG_MID_M;
    const r = PIECES.hangOnWall(p, null, wallsOf(F), mid, ceilOf(F), FURN());
    if (!r) { ctx.hint(t("No wall near enough to hang it on at that height."), true); return; }
    edit((q) => { q.x_m = r.x_m; q.y_m = r.y_m; q.z_m = r.z_m; q.rotation = r.rotation; }, null, true);
    measure = true;
    ctx.hint(t("On the wall, its middle {m} up.", { m: metres(r.z_m + PIECES.sizeOf(p.recipe).h / 2) }));
    sheet(); paint3d();
  }
  function toFloor(dir){
    const p = sel && pieceOf(sel);
    if (!p) return;
    const from = floorById(p.floor_id);
    const floors = ctx.floors().filter(G => !G.fl.parent).map(G => ({ id: G.fl.id, elev: G.fl.elev, elev0: G.fl.elev0, outdoor: G.fl.outdoor }));
    const to = PIECES.floorStep(floors, p.floor_id, dir), F = to && floorById(to);
    if (!F) return;
    if (!edit((q) => { q.floor_id = to; stairFix(q, true); q.z_m = PIECES.clampZ(q.z_m, ceilOf(F), PIECES.sizeOf(q.recipe).h); })) return;
    ctx.setTopFloor(to);                              // the view follows it, so you see where it went
    ctx.redraw();
    ctx.hint(movedTo(towards(from, F, dir), F.fl.name));
    sheet();
  }
  // ── the guides beside the file: a phone scan's furniture and the robot vacuum map's ───────────────────────
  const inBox = (pt, b) => { const dx = pt[0] - b.c[0], dy = pt[1] - b.c[1];
    return Math.abs(dx * b.u[0] + dy * b.u[1]) <= b.hu && Math.abs(dx * b.v[0] + dy * b.v[1]) <= b.hv; };
  /** A guide's footprint as boxes: its rectangle, or a sectional's run and returns (PIECES.partsOf), so the empty
   *  corner of an L is no part of it. */
  const partsOfQ = (q) => (typeof PIECES.partsOf === "function" ? PIECES.partsOf(PIECES.boxOf(q)) : [PIECES.boxOf(q)]);
  /** A placed piece (its box b) stands on guide q: b's middle on one of q's parts, or the middle of q's first part (a
   *  rectangle's middle; a sectional's run) inside b. A coffee table in an L's empty corner stands on nothing. */
  const standsOn = (b, q) => { const parts = partsOfQ(q); return parts.some(x => inBox(b.c, x)) || inBox(parts[0].c, b); };
  // A rug lies under furniture: a placed rug never hides the sofa or bed on it, nor a placed sofa the rug under it.
  const isRug = (q) => !!(q && q.recipe && q.recipe.kind === "rug");
  const placedOn = (c, fid) => Object.values(c.pieces || {}).filter(q => q && String(q.floor_id || "main") === fid).map(q => ({ b: PIECES.boxOf(q), rug: isRug(q) }));
  const covered = (placed, q) => placed.some(x => x.rug === isRug(q) && standsOn(x.b, q));
  /** A guide ({id: piece} beside the file, never in it or the draft): src "scan" a phone scan's furniture, "robot" the
   *  robot vacuum map's, less the shapes this browser was told to forget. Null when there is none. */
  function guides(src = "scan"){
    const f = src === "robot" ? ctx.robot : ctx.scan;
    const all = typeof f === "function" ? f() : null;
    if (!all || src !== "robot") return all;
    const gone = dismissed();
    return Object.fromEntries(Object.entries(all).filter(([id, q]) => q && !gone.has(id)));
  }
  /** The guide's piece this piece stands on, or null: on its floor, the nearest whose footprint holds this piece's
   *  centre (or whose centre this piece's footprint holds), by how close their centres are. */
  function guideUnder(p, src = "scan"){
    const all = guides(src);
    if (!all || !p) return null;
    const mine = PIECES.boxOf(p);
    let best = null, bestD = Infinity;
    for (const q of Object.values(all)) {
      if (!q || String(q.floor_id || "main") !== String(p.floor_id || "main")) continue;
      const theirs = PIECES.boxOf(q), dist = Math.hypot(theirs.c[0] - mine.c[0], theirs.c[1] - mine.c[1]);
      if ((inBox(mine.c, theirs) || inBox(theirs.c, mine)) && dist < bestD) { best = q; bestD = dist; }
    }
    return best;
  }
  /** A guide's pieces for the room this piece stands in (its whole floor when it is in no room, or nothing is picked),
   *  less whatever a placed piece already stands on: {list: [guide pieces], where: the room's name, or "this floor"}.
   *  The robot's: only its plain ones (the clear-cut beds, sofas, tables and counters). */
  /** What the robot's map lays out, by the house's two switches (settings robot_build_rugs / robot_build_furniture,
   *  the robot card's too; the owner, 2026-12-14: "Add a switch to import rugs in the robovac card and furniture
   *  page"): {rugs, furniture}, each on unless set off. */
  function robotKinds(){
    const hs = (ctx.host() || {}).settings || {};
    return { rugs: hs.robot_build_rugs !== false, furniture: hs.robot_build_furniture !== false };
  }
  /** One of the two switches set, saved for the house, and the menu drawn again with it. */
  async function setRobotKind(key, on){
    const host = ctx.host() || {}, hs = host.settings;
    if (typeof host.callWS !== "function") return;
    try {
      await host.callWS({ type: "padspan_ha/settings_set", [key]: !!on });
      if (hs && typeof hs === "object") hs[key] = !!on;
    } catch (e) { ctx.hint(t("Not saved: {why}", { why: (e && e.message) || String(e) }), true); }
    ctx.render();
  }
  function guessOf(p, floorId = null, src = "scan"){
    const all = guides(src), c = cur();
    if (!all || (!p && !floorId) || !c) return null;
    const fid = String(p ? (p.floor_id || "main") : floorId), F = floorById(fid);
    // With a piece picked: its room. From the Build menu, nothing picked: the whole floor showing.
    const room = p && F && F.rooms.find(r => !r.outdoor && Array.isArray(r.pts) && r.pts.length >= 3 && ctx.HOUSE.inPoly(num(p.x_m) ?? 0, num(p.y_m) ?? 0, r.pts));
    const placed = placedOn(c, fid);
    // The robot's: only the kinds its Rugs and Furniture switches take (robotKinds; both on by default).
    const kinds = src === "robot" ? robotKinds() : null;
    const list = Object.values(all).filter(q => q && q.recipe && String(q.floor_id || "main") === fid
      && (src !== "robot" || (q.robot && q.robot.plain
        && (String(q.recipe.kind) === "rug" ? kinds.rugs : kinds.furniture)))
      && (!room || ctx.HOUSE.inPoly(num(q.x_m) ?? 0, num(q.y_m) ?? 0, room.pts))
      && !covered(placed, q));
    return { list, where: room && room.name ? String(room.name) : t("this floor") };
  }
  /** A guess into the draft, as pieces of their own (new ids, "Imported"), one step: a scan's as it saw them, the
   *  robot's as its likeliest kind each, squared to their room. A box whose kind and height the scan guessed keeps
   *  its guess (scan_guess), for the usage report to see whether it held (ws_house3d_import.scan_guess_saved). */
  function placeGuess(guess, src = "scan"){
    const robot = src === "robot";
    const list = guess.list.map(q => (robot ? { piece: robotPiece(q, q.robot.kinds[0]), square: true }
      : { piece: (({ height_guessed: guessed, scan_seen: _seen, ...own }) => {   // what the scans said of it stays with the guide
        const { kind, width_m, depth_m, height_m } = own.recipe;
        return { ...copy(own), id: PIECES.newPieceId(), origin: "import", ...(guessed === true ? { scan_guess: { kind, width_m, depth_m, height_m } } : {}) };
      })(q) }));
    if (!list.length) return;
    tele(robot ? "house3d_robot:plain" : "house3d_scan_fill");
    add(list, null, robot ? t("Placed the robovac map's plain ones for {where} ({n})", { where: guess.where, n: list.length })
      : t("Placed the scan's guess for {where} ({n})", { where: guess.where, n: list.length }));
  }
  /** This piece's size set from a guide's: across and deep as it measured them, the two swapped where this piece stands
   *  a quarter turn from the guide's, so the footprints lie the same way; its height the scan's (the robot's map has
   *  none, nor a DXF scan's piece, whose height is only guessed: the piece keeps its own). Never moved or turned. */
  function sizeTo(under, src = "scan"){
    const p = sel && pieceOf(sel);
    if (!p || !under) return;
    const us = PIECES.sizeOf(under.recipe);
    const off = (((Number(p.rotation) || 0) - (Number(under.rotation) || 0)) % 180 + 180) % 180;
    const quarter = off > 45 && off < 135;
    if (edit((q) => {
      q.recipe.width_m = Math.round((quarter ? us.d : us.w) * 1000) / 1000;
      q.recipe.depth_m = Math.round((quarter ? us.w : us.d) * 1000) / 1000;
      if (src !== "robot" && under.height_guessed !== true) q.recipe.height_m = Math.round(us.h * 1000) / 1000;
      tidyRecipe(q);
      const F = floorById(q.floor_id);
      if (F) q.z_m = PIECES.clampZ(q.z_m, ceilOf(F), PIECES.sizeOf(q.recipe).h);
    }) !== false) {
      tele(src === "robot" ? "house3d_robot:sized" : "house3d_scan_size");
      ctx.hint(src === "robot" ? t("Sized to the robovac's map. Undo puts it back.") : t("Sized to the scan. Undo puts it back."));
      sheet();
    }
  }

  // ── the robot vacuum's map (robot_furnish.py) ───────────────────────────────────────────────────────────
  function dismissed(){
    try { const v = JSON.parse((ctx.pref && ctx.pref.get(ROBOT_GONE_KEY)) || "[]"); return new Set(Array.isArray(v) ? v.map(String) : []); }
    catch (_) { return new Set(); }
  }
  /** Each room's floor from the robot (robot_floors.py), in two steps, each one Undo. The first (Floors from the robot)
   *  takes the floor type the robot's app keeps for each room (no AI), for rooms with no floor chosen yet; where the
   *  robot has photos and an AI is chosen, it opens a panel that says how many and which AI would read them. Only that
   *  panel's Send button sends them (photos = true; they can show people and pets, a cloud AI is paid per photo): their
   *  material and colour go to the rooms that still have no floor of their own, or the robot's type from the first step. */
  let floorsAsk = null, robotTyped = new Set();     // the panel's offer of the photos: {n, ai, local, busy}
  async function robotFloors(photos = false){
    const host = ctx.host() || {}, call = typeof host.callWS === "function" ? host.callWS : null, map = ctx.robotMap ? ctx.robotMap() : null;
    if (!call || !map) { ctx.hint(t("No connection to Home Assistant."), true); return; }
    const ask = photos ? floorsAsk : null;           // the panel whose Send this is: closed when its read ends
    if (photos) {
      if (!ask || ask.busy) return;
      ask.busy = true; sheet();
      ctx.hint(t("Reading the robovac's photos… with a local AI this can take a few minutes."));
    }
    const done = () => { if (ask && floorsAsk === ask) closeFloors(); };   // not a panel opened since
    let r = null;
    try { r = await call({ type: "padspan_ha/house3d_robot_floors", stills: photos }); }
    catch (e) { done(); ctx.hint(String((e && (e.message || e.code)) || t("The robovac's floors could not be read.")), true); return; }
    r = r || {};
    const mats = (ctx.FIN && ctx.FIN.FLOOR_MATERIALS) || [], base = cur() || {}, mine = (n) => !!(base.rooms && base.rooms[n] && base.rooms[n].floor);
    if (photos) {
      done();
      const stills = r.stills || {}, names = Object.keys(stills).filter(n => mats.includes(stills[n].floor) && (!mine(n) || robotTyped.has(n)));
      if (!names.length) { ctx.hint(WHY_STILLS[r.why] ? WHY_STILLS[r.why](r) : t("None of the robovac's photos could be read."), true); return; }
      const ok = finishEdit((rooms) => {
        for (const n of names) {
          const q = { ...(rooms[n] || {}), floor: stills[n].floor };
          if (stills[n].colour) q.floor_colour = stills[n].colour; else delete q.floor_colour;
          rooms[n] = q;
        }
      }, null);
      if (!ok) { ctx.hint(t("Nothing was changed: the editor was closed or saved meanwhile."), true); return; }
      tele("house3d_finish:robot");
      ctx.hint(t("From the robovac's photos: {n} rooms' floors and colours ({read} of {of} photos read). One Undo takes them back; nothing is kept until Save.",
        { n: names.length, read: r.read || 0, of: r.photos || 0 }));
      return;
    }
    const types = r.types || {}, names = Object.keys(types).filter(n => mats.includes(types[n]) && !mine(n));
    let said = "";
    if (names.length) {
      const ok = finishEdit((rooms) => { for (const n of names) { const q = { ...(rooms[n] || {}), floor: types[n] }; delete q.floor_colour; rooms[n] = q; } }, null);
      if (!ok) { ctx.hint(t("Nothing was changed: the editor was closed or saved meanwhile."), true); return; }
      robotTyped = new Set(names);
      tele("house3d_finish:robot");
      said = t("From the robovac: {n} rooms' floors, where none was chosen yet. One Undo takes them back; nothing is kept until Save.", { n: names.length });
      const kinds = new Set(Object.values(types));
      if (Object.keys(types).length > 2 && kinds.size === 1 && MATERIAL_WORDS[[...kinds][0]]) {
        said += " " + t("The robovac says {floor} for every room: if that is only its default, set each room's floor in its app, or here by tapping the floor.", { floor: MATERIAL_WORDS[[...kinds][0]]() });
      }
    } else said = Object.keys(types).length ? t("Every room the robovac knows already has a floor chosen: nothing was changed.") : t("The robovac's app keeps no floor type for its rooms.");
    // Its photos: never sent without the panel's Send (offered only while Furnish is still open).
    if ((r.photos || 0) > 0 && r.ai_task && shownNow) {
      floorsAsk = { n: r.photos, ai: r.ai_name || r.ai_task, local: r.ai_local === true, busy: false };
      sel = null; robotPick = null; roomSel = null; wallMark = null;
      sheet(); paint3d(); ctx.paintEditor();
    } else if (WHY_STILLS[r.why]) said += " " + WHY_STILLS[r.why](r);
    ctx.hint(said);
  }
  function closeFloors(){ if (!floorsAsk) return; floorsAsk = null; sheet(); }
  /** The robot's photos offered: how many, the AI that would read them, what they can show; Send sends them. */
  function floorsSheet(el){
    const a = floorsAsk;
    el.innerHTML = "";
    el.classList.add("fur");
    const h = d("h4");
    h.append(d("span", null, t("Floors from the robovac")), btn("✕", t("Close"), () => closeFloors(), "la3d-x"));
    el.appendChild(h);
    el.appendChild(d("div", "la3d-sec", t("Colours from its photos")));
    el.appendChild(d("p", "la3d-sub", t("{n} of the robovac's photos could give the floors their colours, read by {ai}. They can show people or pets{cloud}.",
      { n: a.n, ai: a.ai, cloud: a.local ? "" : t(", and a cloud AI is paid per photo") })));
    const go = btn(a.busy ? t("Reading…") : tn(a.n, "Send {n} photo", "Send {n} photos"), t("Send them to the AI chosen in Settings → AI: each room's floor and its colour. One Undo takes them back"),
      () => robotFloors(true));
    go.disabled = a.busy;
    go.setAttribute("data-la3d-robot", "floor-photos");
    const acts = d("div", "la3d-acts");
    acts.append(seg(go));
    el.appendChild(acts);
    el.appendChild(d("p", "la3d-keys", t("Nothing is kept until Save.")));
    el.classList.add("on");
    return true;
  }
  // Why the robot's photos can't give the floors their colours (robot_floors.py why).
  const WHY_STILLS = {
    no_photos: () => t("The robovac keeps no photos yet: switch on its obstacle pictures in its app or in Home Assistant, let it clean, and the floors' colours can come from them."),
    no_ai: () => t("Choose an AI in Settings → AI and the robovac's photos can give each floor its colour too."),
    photos_off: () => t("Reading photos is switched off in Settings → AI."),
    busy: () => t("The robovac's photos are being read already."),
    ai_failed: (r) => t("The AI could not read the robovac's photos: {why}", { why: r.message || "?" }),
    photo_failed: (r) => t("The robovac's photos could not be had from its integration: {why}", { why: r.message || "?" }),
    no_robot: () => t("No robovac is linked to this floor."),
  };
  /** The robot card's Build furniture from its map and Floors from the robot (the host's robotBuild: the panel's
   *  ?robot=build or ?robot=floors, {at, what}), done once each, as soon as Furnish is open with the robot's map read,
   *  on the robot's floor. Floors: Build ▾'s Floors from the robot pressed. Furniture: that map shown under the house,
   *  and the plain pieces it found (beds, sofas, tables, counters, rugs: Place all plain ones) placed as one step, one
   *  Undo, kept only by Save; nothing plain to place: the map shown, and the message says what comes when. */
  let robotBuilt = 0;
  function robotBuild(){
    const want = (ctx.host() || {}).robotBuild || {}, at = Number(want.at) || 0, map = ctx.robotMap ? ctx.robotMap() : null;
    if (!at || at === robotBuilt || !shownNow || !map || !floorById(map.floor_id) || !cur()) return;
    robotBuilt = at;
    if (typeof ctx.setTopFloor === "function") ctx.setTopFloor(map.floor_id);
    if (want.what === "floors") { robotFloors(); return; }
    if (!robotOn) setRobot(true);
    const g = guessOf(null, String(map.floor_id), "robot");
    if (g && g.list.length) { placeGuess(g, "robot"); tele("house3d_robot:built"); }
    else ctx.hint(robotLeft(map.floor_id).length
      ? t("The robovac's map is under the house: tap a dashed outline to say what it is. Nothing is kept until Save.")
      : t("The robovac's map shows no furniture yet: what it drove round shows after two cleans, its rugs and what it names itself after one."));
  }
  /** Can the robot's doorways and openings be had: a Dreame or MOVA robot's map data names them (robot_map's dreame),
   *  or, any robot, the passages its map shows it drove through between two rooms (robot_map's passages); and the
   *  floor is drawn? */
  function robotDoorsHere(){
    const map = ctx.robotMap ? ctx.robotMap() : null;
    if (!map || !ctx.DRAFT || !floorById(map.floor_id)) return false;
    const named = !!(map.dreame && map.camera && Array.isArray(map.robot_to_m) && ctx.hass && ctx.hass());
    return named || (Array.isArray(map.passages) && map.passages.length > 0);
  }
  /** The doorways and openings the robot's map data names (robovac_link.js readMapData: doors), placed on the floor's
   *  walls as a file's doors are (live_aboard_import.js placeOpening), into the draft as one step: only where nothing
   *  is drawn yet. */
  async function robotDoors(){
    const map = ctx.robotMap ? ctx.robotMap() : null, hass = ctx.hass ? ctx.hass() : null, F = map ? floorById(map.floor_id) : null, D = ctx.DRAFT;
    if (!map || !F || !D) return;
    // The robot's own list of its doors (a Dreame or MOVA robot's map data, in its units), else the passages its map
    // shows it drove through (robot_furnish.passages, in the floor's metres already).
    let doors = null, toM = map.robot_to_m;
    const [RL, IM] = await Promise.all([map.dreame && hass ? modOf("robovac_link.js") : null, modOf("live_aboard_import.js")]);
    if (RL) { try { const md = await RL.readMapData(hass, map.camera); doors = md && md.doors && md.doors.length ? md.doors : null; } catch (_) { doors = null; } }
    if (!doors && Array.isArray(map.passages) && map.passages.length) { doors = map.passages; toM = [1, 0, 0, 0, 1, 0]; }
    if (!doors || !IM || !IM.placeOpening || !IM.wallsOfPieces) { ctx.hint(t("The robovac's map could not be read just now. Try again once it is back on its dock."), true); return; }
    const W = IM.wallsOfPieces(F.fl, (F.pieces || []).map(P => P.pc).filter(Boolean)), taken = new Map(), list = [];
    for (const dr of D.robotDoorsIn(doors, toM)) {
      const got = IM.placeOpening({ kind: "doorway", a_m: dr.a_m, b_m: dr.b_m, head_m: D.DOOR_HEAD_M }, W, taken);
      if (!got || !got.rec) continue;
      const opening = got.width > D.ROBOT_DOORWAY_MAX_M;
      list.push({ rec: opening ? { ...got.rec, head_m: D.ROBOT_OPENING_HEAD_M } : got.rec, opening });
    }
    if (!list.length) { ctx.hint(t("The robovac's map shows no doorway or opening that is not drawn already.")); return; }
    if (!ctx.change((c) => { for (const o of list) c.openings[D.newOpeningId("doorway")] = o.rec; })) {
      ctx.hint(t("Nothing was changed: the editor was closed or saved meanwhile."), true); return;
    }
    tele("house3d_robot:openings");
    ctx.redraw();
    const openings = list.filter(o => o.opening).length;
    ctx.hint(t("From the robovac's map: {d} doorways, {o} openings. One Undo takes them back; nothing is kept until Save.", { d: list.length - openings, o: openings }));
  }
  /** The robot's shapes on a floor, less those forgotten and those a placed piece already stands on. */
  function robotLeft(fid){
    const all = guides("robot"), c = cur();
    if (!all || !c) return [];
    const placed = placedOn(c, String(fid));
    return Object.values(all).filter(q => q && q.recipe && q.robot && String(q.floor_id || "main") === String(fid)
      && !covered(placed, q));
  }
  /** A robot shape as a piece of kind entry.kind ({kind, label?, params?}): the kind's own recipe at the shape's size (a
   *  bed's length its depth; an L sofa its sectional's), its front to the floor the robot reached; "import", source
   *  "robot" (the owner's decision 4: no new origin). */
  function robotPiece(q, entry){
    const r = q.robot || {}, kind = String(entry.kind || "other"), base = recipeFor(kind);
    let w = r.long, dd = r.short, rot = r.rot_long;
    if (kind === "sofa" && r.l && entry.params && entry.params.sectional) { w = r.l.width_m; dd = r.l.depth_m; rot = r.l.rotation; }
    else if (LONG_DEPTH.has(kind)) { w = r.short; dd = r.long; rot = r.rot_short; }
    const recipe = { ...base, params: { ...(base.params || {}), ...(entry.params || {}) }, width_m: num(w) ?? 0.6, depth_m: num(dd) ?? 0.6 };
    const p = PIECES.makePiece(recipe, String(q.floor_id || "main"), { x: q.x_m, y: q.y_m, rotation: rot }, "import");
    p.source = "robot";
    if (entry.label) p.label = labelWord(entry.label);
    return p;
  }
  /** The report's word for a kind picked (live_aboard_house.js ROBOT_KINDS; an island its own). */
  const robotWord = (entry) => (entry.label === "Island" ? "island"
    : ((ctx.HOUSE && ctx.HOUSE.ROBOT_KINDS) || []).includes(entry.kind) ? entry.kind : "other");
  function placeRobot(q, entry){
    robotPick = null;
    tele(`house3d_robot:picked:${robotWord(entry)}`);
    add([{ piece: robotPiece(q, entry), square: true }], null, t("From the robovac's map"));
    paintRobot();
  }
  function dismissRobot(id){
    const s = [...dismissed().add(String(id))].slice(-ROBOT_GONE_MAX);
    try { if (ctx.pref) ctx.pref.set(ROBOT_GONE_KEY, JSON.stringify(s)); } catch (_) { /* private mode: forgotten for this page */ }
    tele("house3d_robot:dismissed");
    robotPick = null;
    ctx.hint(t("Forgotten on this browser: it won't be offered again here."));
    sheet(); paintRobot();
  }
  function setRobot(on){
    robotOn = !!on;
    if (!robotOn) robotPick = null;
    if (robotOn) tele("house3d_robot:shown");
    ctx.hint(robotOn ? t("The robovac's map is under the house: tap a dashed outline to say what it is. Nothing is kept until Save.") : "");
    sheet(); paintRobot();
  }
  /** The robot's shape under (x, y) metres on floor fid (the smallest that holds it), or null. */
  function robotHit(fid, x, y){
    let best = null, area = Infinity;
    for (const q of robotLeft(fid)) {
      const b = PIECES.boxOf(q);
      if (partsOfQ(q).some(x0 => inBox([x, y], x0)) && b.hu * b.hv < area) { best = q.id; area = b.hu * b.hv; }
    }
    return best;
  }
  function robotAtScreen(x, y){
    for (const F of ctx.floors().filter(G => G.group.visible && !G.fl.outdoor).sort((a, b) => b.fl.elev - a.fl.elev)) {
      const at = onPlane(x, y, F.fl.elev);
      const id = at ? robotHit(F.fl.id, at[0], at[1]) : null;
      if (id) return id;
    }
    return null;
  }
  function openRobot(id){
    robotPick = id; sel = null; roomSel = null; wallMark = null; floorsAsk = null;
    sheet(); paintRobot(); ctx.paintEditor();
  }
  const kindName = (kind) => { const B = FURN(), b = B && B.FURNITURE && B.FURNITURE[kind]; return (b && b.name) || pieceName({ recipe: { kind } }, null); };
  const entryName = (e) => {
    if (e.label) return labelWord(e.label);
    const sec = e.params && e.params.sectional;
    return sec === "l_left" ? t("Sofa, L to the left") : sec === "l_right" ? t("Sofa, L to the right") : kindName(e.kind);
  };
  /** A robot shape's panel: what it likely is, each kind a button that places it; any other kind; Not furniture. */
  function robotSheet(el){
    const q = (guides("robot") || {})[robotPick];
    if (!q || !q.robot) { robotPick = null; el.innerHTML = ""; el.classList.remove("on", "fur"); return false; }
    const r = q.robot, B = FURN();
    el.innerHTML = "";
    el.classList.add("fur");
    const h = d("h4");
    h.append(d("span", null, t("From the robovac's map")), btn("✕", t("Close"), () => { robotPick = null; sheet(); paintRobot(); }, "la3d-x"));
    el.appendChild(h);
    const seen = Number(r.seen) || 0;
    const said = [(CONF_WORDS[r.confidence] || CONF_WORDS.unsure)(), r.room || null, `${metres(r.long)} × ${metres(r.short)}`,
                  tn(seen, "seen in {n} clean", "seen in {n} cleans")].filter(Boolean).join(" · ");
    el.appendChild(d("p", "la3d-sub", said));
    el.appendChild(d("div", "la3d-sec", t("What is it?")));
    const acts = d("div", "la3d-acts");
    for (const e of Array.isArray(r.kinds) ? r.kinds : []) {
      const b = btn(entryName(e), t("Place it as this: the robovac's size and place, its height the kind's own. Drag and change it after"), () => placeRobot(q, e));
      b.setAttribute("data-la3d-robot-kind", String(e.kind));
      acts.appendChild(seg(b));
    }
    el.appendChild(acts);
    const kinds = B && Array.isArray(B.FURNITURE_KINDS) ? B.FURNITURE_KINDS.filter(k => k !== "stairs" && B.FURNITURE[k] && B.FURNITURE[k].group === "furniture") : [];
    if (kinds.length) {
      const pick = d("select", "la3d-fin");
      pick.setAttribute("aria-label", t("Something else"));
      pick.appendChild(d("option", null, t("Something else…")));
      for (const k of kinds) { const o = d("option", null, kindName(k)); o.value = k; pick.appendChild(o); }
      pick.addEventListener("change", guard(() => { if (pick.value && kinds.includes(pick.value)) placeRobot(q, { kind: pick.value }); }));
      el.appendChild(pick);
    }
    const no = btn(t("Not furniture"), t("Forget this shape on this browser: a bag, a box, a pet's bed"), () => dismissRobot(q.id));
    no.setAttribute("data-la3d-robot", "dismiss");
    const row2 = d("div", "la3d-acts");
    row2.append(seg(no));
    el.appendChild(row2);
    el.appendChild(d("p", "la3d-keys", t("Nothing is kept until Save.")));
    el.classList.add("on");
    return true;
  }
  // The marks: the robot's map, faint, on its floor, and each shape's outline dashed (amber: a plain one), on its floor
  // so they hide with it; drawn again only when what they show changes.
  const robotMat = { plain: new THREE.LineDashedMaterial({ color: 0xfbbf24, dashSize: 0.18, gapSize: 0.12, depthTest: false, transparent: true, opacity: 0.95 }),
                     other: new THREE.LineDashedMaterial({ color: 0x5eead4, dashSize: 0.18, gapSize: 0.12, depthTest: false, transparent: true, opacity: 0.9 }),
                     pick: new THREE.LineBasicMaterial({ color: 0xffffff, depthTest: false, transparent: true, opacity: 1 }) };
  let robotDrawn = [], robotKey = "", robotUnder = null;
  function clearRobot(){
    for (const o of robotDrawn) { if (o.parent) o.parent.remove(o); if (o.geometry) o.geometry.dispose(); }
    robotDrawn = [];
    robotKey = "";
  }
  /** The robot's map as a faint picture on its floor (its pixels through to_m), made once a picture. */
  function underlayFor(F, m){
    if (!robotUnder || robotUnder.src !== m.png_base64) {
      if (robotUnder) { robotUnder.mesh.geometry.dispose(); robotUnder.mat.dispose(); if (robotUnder.tex) robotUnder.tex.dispose(); }
      let tex = null;
      try {
        tex = new THREE.TextureLoader().load(`data:image/png;base64,${m.png_base64}`, () => ctx.render());
        tex.magFilter = THREE.NearestFilter;
        if (THREE.SRGBColorSpace) tex.colorSpace = THREE.SRGBColorSpace;
      } catch (_) { tex = null; }                   // no picture here: the outlines alone
      const A = m.to_m, at = (i, j) => [A[0] * i + A[1] * j + A[2], A[3] * i + A[4] * j + A[5]];
      const c = [at(0, 0), at(m.w, 0), at(m.w, m.h), at(0, m.h)];
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.Float32BufferAttribute(c.flatMap(p => [p[0], 0, p[1]]), 3));
      g.setAttribute("uv", new THREE.Float32BufferAttribute([0, 1, 1, 1, 1, 0, 0, 0], 2));
      g.setIndex([0, 1, 2, 0, 2, 3]);
      const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: 0.5, depthWrite: false, side: THREE.DoubleSide, forceSinglePass: true,
        polygonOffset: true, polygonOffsetFactor: -1, polygonOffsetUnits: -2 });
      const mesh = new THREE.Mesh(g, mat);
      mesh.renderOrder = 3;
      robotUnder = { src: m.png_base64, mesh, mat, tex };
    }
    robotUnder.mesh.position.set(0, F.fl.elev + 0.006, 0);
    return robotUnder.mesh;
  }
  function paintRobot(){
    const all = guides("robot");
    bRobot.setAttribute("aria-pressed", String(robotOn));
    const on = robotOn && ctx.active() && !!all;
    const shownF = on ? ctx.floors().filter(F => F.group.visible && !F.fl.outdoor) : [];
    const lists = shownF.map(F => [F, robotLeft(F.fl.id)]);
    const map = on && typeof ctx.robotMap === "function" ? ctx.robotMap() : null;
    const key = on ? JSON.stringify([lists.map(([F, l]) => [F.group.uuid, l.map(q => [q.id, q.x_m, q.y_m, q.rotation, q.recipe.width_m, q.recipe.depth_m])]),
      robotPick, map && map.png_base64 ? map.png_base64.length + String(map.floor_id) : null]) : "";
    if (key === robotKey) return;
    clearRobot();
    if (robotUnder && robotUnder.mesh.parent) robotUnder.mesh.parent.remove(robotUnder.mesh);
    robotKey = key;
    if (!on) { ctx.render(); return; }
    for (const [F, list] of lists) {
      if (map && map.png_base64 && String(map.floor_id) === String(F.fl.id) && Array.isArray(map.to_m) && map.to_m.length === 6) F.group.add(underlayFor(F, map));
      for (const q of list) {
        const pts = typeof PIECES.outlineOf === "function" ? PIECES.outlineOf(q) : PIECES.cornersOf(PIECES.boxOf(q));
        const g = new THREE.BufferGeometry();
        const y = F.fl.elev + 0.03;
        g.setAttribute("position", new THREE.Float32BufferAttribute(pts.flatMap(p => [p[0], y, p[1]]), 3));
        const line = new THREE.LineLoop(g, q.id === robotPick ? robotMat.pick : q.robot.plain ? robotMat.plain : robotMat.other);
        line.computeLineDistances();
        line.renderOrder = 39; line.frustumCulled = false;
        line.userData.robotId = q.id;
        F.group.add(line);
        robotDrawn.push(line);
      }
    }
    ctx.render();
  }

  function duplicate(){
    const p = sel && pieceOf(sel);
    if (!p) return;
    const twin = PIECES.duplicateOf(p);
    if (ctx.change((c) => { c.pieces[twin.id] = twin; })) { select(twin.id); ctx.redraw(); ctx.hint(t("Duplicated: the copy is selected.")); }
  }
  function remove(){
    const p = sel && pieceOf(sel);
    if (!p) return;
    if (ctx.change((c) => { delete c.pieces[p.id]; })) { select(null); ctx.redraw(); ctx.hint(t("Deleted the {what}. Undo brings it back.", { what: low(pieceName(p, FURN())) })); }
  }

  // ── where things are ──────────────────────────────────────────────────────
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(), plane = new THREE.Plane(), hitV = new THREE.Vector3();
  const UP = new THREE.Vector3(0, 1, 0);
  function rayAt(x, y){
    const v = ctx.viewAt(x, y);
    if (!v || !v.camera || !v.rect.width || !v.rect.height) return null;
    ndc.set((x - v.rect.left) / v.rect.width * 2 - 1, -((y - v.rect.top) / v.rect.height) * 2 + 1);
    v.camera.updateMatrixWorld();
    ray.setFromCamera(ndc, v.camera);
    return ray;
  }
  function pieceAt(x, y){
    const r = rayAt(x, y);
    if (!r) return null;
    const shown = ctx.layer.shown();
    const hits = r.intersectObjects(shown.map(s => s.root), true);
    // Nothing hidden is picked: a piece behind a wall or under a floor that
    // shows (a sofa under the bedroom upstairs), as the view's own presses.
    const occ = [];
    for (const F of ctx.floors()) if (F.group.visible) { if (F.tiles) occ.push(F.tiles); if (F.solid) occ.push(F.solid); }
    const wall = occ.length ? r.intersectObjects(occ, false)[0] : null;
    for (const h of hits) {
      if (wall && wall.distance < h.distance) return null;
      let o = h.object;
      while (o && !(o.userData && o.userData.pieceId)) o = o.parent;
      if (o && pieceOf(o.userData.pieceId)) return o.userData.pieceId;
    }
    return null;
  }
  function onPlane(x, y, h){
    const r = rayAt(x, y);
    if (!r) return null;
    plane.set(UP, -h);
    return r.ray.intersectPlane(plane, hitV) ? [hitV.x, hitV.z] : null;
  }

  // ── presses (the view hands them over while the tool is on) ──────────────
  function down(e){
    closeMenu();
    const v = ctx.viewAt(e.clientX, e.clientY);
    if (v && v.camera) lastCam = v.camera;
    measure = false; burst = null;
    const id = pieceAt(e.clientX, e.clientY);
    if (!id) return "tap";
    const p = pieceOf(id), F = floorById(p.floor_id);
    if (id !== sel) select(id);
    const at = F ? onPlane(e.clientX, e.clientY, F.fl.elev + (p.z_m || 0)) : null;
    if (!at) return "tap";
    gesture = { id, x0: e.clientX, y0: e.clientY, off: [p.x_m - at[0], p.y_m - at[1]], h: F.fl.elev + (p.z_m || 0),
                rot: p.rotation || 0, moved: false, snapped: false, group: `drag:${id}:${Math.random()}` };
    return "drag";
  }
  function move(e){
    const g = gesture;
    if (!g) return;
    if (!g.moved && Math.hypot(e.clientX - g.x0, e.clientY - g.y0) <= SLOP) return;
    g.moved = true;
    const at = onPlane(e.clientX, e.clientY, g.h);
    const p = pieceOf(g.id);
    if (!at || !p) return;
    const F = floorById(p.floor_id);
    const want = { ...p, x_m: Math.round((at[0] + g.off[0]) * 1000) / 1000, y_m: Math.round((at[1] + g.off[1]) * 1000) / 1000, rotation: g.rot };
    const s = PIECES.snapToWall(want, null, wallsOf(F), PIECES.SNAP_M, FURN());
    g.snapped = !!s;
    measure = true;
    ctx.change((c) => {
      const q = c.pieces[g.id];
      if (!q) return;
      q.x_m = s ? s.x_m : want.x_m; q.y_m = s ? s.y_m : want.y_m; q.rotation = s ? s.rotation : g.rot;
    }, g.group, { piece: g.id });
    paint3d();
  }
  function up(){
    const g = gesture;
    gesture = null;
    if (!g) return;
    lastDrag = { id: g.id, moved: g.moved, snapped: g.snapped };
    measure = false;
    if (g.moved) {
      ctx.redraw();
      const p = pieceOf(g.id), warns = p ? checksOf(p) : [];
      fitHint = warns.length ? fitText(warns[0], nameOf) : null;
      ctx.hint(fitHint || (g.snapped ? t("Its back is against the wall.") : t("Moved.")), !!fitHint);
    }
    sheet();
    paint3d();
  }
  /** A tap on nothing picked: a room's floor opens its floors and walls (anywhere else closes them); with a piece picked, as before. */
  function tap(e){
    gesture = null;
    if (sel) { select(null); return; }
    // The robot's map showing: a tap on one of its shapes opens its panel.
    const rid = e && robotOn ? robotAtScreen(e.clientX, e.clientY) : null;
    if (rid) { openRobot(rid); return; }
    if (robotPick) { robotPick = null; sheet(); paintRobot(); return; }
    if (floorsAsk) { closeFloors(); return; }
    const hit = e && ctx.FIN ? roomAt(e.clientX, e.clientY) : null;
    if (hit) openRoom(hit.F, hit.room);
    else if (roomSel) closeRoom();
  }
  function cancel(){ gesture = null; }
  function hover(e){ return pieceAt(e.clientX, e.clientY) ? "grab" : ""; }

  // ── drawing the marks ─────────────────────────────────────────────────────
  /** The picked piece's outline, where the piece is drawn now (green, amber
   *  with a fit warning). render: ask for a frame (a redraw has one coming). */
  function paint3d(render = true){
    paintRobot();
    const p = sel && pieceOf(sel), F = p && floorById(p.floor_id);
    if (!p && markWall()) { paintGaps(null, null); if (render) ctx.render(); return; }
    if (!p || !F || !ctx.active()) {
      const was = outline.visible || gapsNow.length > 0;
      outline.visible = false;
      if (outline.parent) outline.parent.remove(outline);
      paintGaps(null, null);
      if (was && render) ctx.render();
      return;
    }
    // From the draft itself (the piece is drawn there a frame later).
    if (outline.parent !== F.group) { if (outline.parent) outline.parent.remove(outline); F.group.add(outline); }
    const s = PIECES.sizeOf(p.recipe);
    outline.position.set(num(p.x_m) ?? 0, F.fl.elev + (num(p.z_m) ?? 0), num(p.y_m) ?? 0);
    outline.rotation.set(0, PIECES.yawOfRot(p.rotation), 0);
    outline.scale.set(s.w + 0.04, s.h + 0.02, s.d + 0.04);
    outlineMat.color.set(checksOf(p).length ? COL.warn : COL.sel);
    outline.visible = true;
    paintGaps(p, F);
    if (render) ctx.render();
  }
  /** The lines to the nearest walls, while it moves (and after a nudge). */
  function paintGaps(p, F){
    gapsNow = measure && p && F ? PIECES.wallGaps(p, null, wallsOf(F)) : [];
    gapMarks.forEach((M, i) => {
      const g = gapsNow[i];
      if (!g) { M.line.visible = false; M.label.sp.visible = false; return; }
      if (M.line.parent !== F.group) {
        for (const o of [M.line, M.label.sp]) { if (o.parent) o.parent.remove(o); F.group.add(o); }
      }
      const y = F.fl.elev + (num(p.z_m) ?? 0) + 0.03, dx = g.to[0] - g.from[0], dy = g.to[1] - g.from[1];
      M.line.position.set((g.from[0] + g.to[0]) / 2, y, (g.from[1] + g.to[1]) / 2);
      M.line.rotation.set(0, Math.atan2(-dy, dx), 0);
      M.line.scale.set(Math.max(0.005, g.d), 0.02, 0.02);
      M.line.visible = true;
      M.label.set(`${g.d.toFixed(2)} m`);
      M.label.sp.position.set((g.from[0] + g.to[0]) / 2, y + 0.04, (g.from[1] + g.to[1]) / 2);
      M.label.sp.visible = true;
    });
  }

  return {
    get selected(){ return sel; },
    /** Furnish on (the tool is open) or off. */
    show(on){
      if (!!on === shownNow) return;
      shownNow = !!on;
      bar.style.display = on ? "" : "none";
      keys(!!on);
      if (on) { loadFlows().catch(() => {}); robotBuild(); }
      else { closeMenu(); closeFlow(); sel = null; roomSel = null; wallMark = null; gesture = null; picker = null; measure = false; robotPick = null; floorsAsk = null; paint3d(); }
    },
    sheet, down, move, up, tap, cancel, hover, paint3d, select,
    /** After Undo, Redo, Discard or a Save: the selection only if it is still there. */
    refresh(){ if (sel && !pieceOf(sel)) sel = null; if (roomSel && !roomOf(roomSel)) { roomSel = null; wallMark = null; } picker = null; measure = false; burst = null; paint3d(); robotBuild(); },
    robotBuild,
    /** A Save went in (the editor's): the report counts one that kept a piece placed from the robot's map. */
    saved(changes){
      const ps = changes && changes.pieces && typeof changes.pieces === "object" ? Object.values(changes.pieces) : [];
      if (ps.some(q => q && q.source === "robot")) tele("house3d_robot:saved");
    },
    /** For the harness and a test: the robot's map on or off, and a tap at (x, y) metres on a floor, as on screen. */
    robotShow(on){ setRobot(on); return robotOn; },
    robotTapAt(fid, x, y){ const id = robotOn ? robotHit(fid, x, y) : null; if (id) openRobot(id); else tap(null); return id; },
    /** Every frame (the view draws nothing at rest, so this asks for none). */
    layout(){
      if (menuOpen) placeMenu();
      // The Robot map button: there while the robot's map has shapes (they come with the file's read, at any time).
      const rb = typeof ctx.robot === "function" ? ctx.robot() : null, want = rb && Object.keys(rb).length ? "" : "none";
      if (bRobot.style.display !== want) bRobot.style.display = want;
    },
    state(){
      return { sel, room: roomSel ? { ...roomSel } : null, wallMark: wallMark ? { ...wallMark } : null, menu: menuOpen, flows: mods ? Object.keys(mods).filter(k => mods[k]) : null, gesture: gesture ? { id: gesture.id, moved: gesture.moved, snapped: gesture.snapped } : null,
               checks: sel && pieceOf(sel) ? checksOf(pieceOf(sel)).map(w => w.kind) : [], outline: outline.visible ? "#" + outlineMat.color.getHexString() : null,
               flowOpen: !!flowEl, picker: !!picker, lastDrag, keys: keysOn, right: rightOnPlan().map(mm),
               robot: { on: robotOn, pick: robotPick, drawn: robotDrawn.map(o => o.userData.robotId), under: !!(robotUnder && robotUnder.mesh.parent),
                        bar: bRobot.style.display !== "none" },
               gaps: gapsNow.map((g, i) => ({ side: g.side, d: g.d, label: gapMarks[i].label.text, shown: gapMarks[i].line.visible && !!gapMarks[i].line.parent })) };
    },
    /** For the harness and a test: add a piece of a kind, as Build does. */
    build(kind){ add([{ recipe: recipeFor(kind) }]); return sel; },
    /** A stair off a plan as Build would place it (the Plans tool puts it in the
     *  draft): on its floor, up to the next, its rise the gap, squared to its
     *  room, no rail until a person chooses one. Null until the builders are here. */
    /** Build ▾ open (the Plans tool's Add by hand, from its what's-missing pass). */
    openBuild(){ if (!menuOpen) toggleMenu(); },
    planStair(g, floorId, label){
      const base = recipeFor("stairs");
      if (!base || base.kind !== "stairs") return null;
      const recipe = { ...base, params: { ...(base.params || {}), shape: g.shape || "straight", style: "closed", rail: "none" }, width_m: g.width_m, depth_m: g.depth_m };
      const p = PIECES.makePiece(recipe, floorId, { x: g.x_m, y: g.y_m, rotation: g.rotation }, "build");
      p.label = label;
      inRange(p.recipe);
      stairFix(p);
      squareInRoom(p);
      return p;
    },
    dispose(){
      closeFlow(); keys(false);
      if (outline.parent) outline.parent.remove(outline);
      outlineGeo.dispose(); outlineMat.dispose();
      for (const M of gapMarks) { for (const o of [M.line, M.label.sp]) if (o.parent) o.parent.remove(o); M.label.tex.dispose(); M.label.mat.dispose(); }
      gapGeo.dispose(); gapMat.dispose();
      clearRobot();
      if (robotUnder) { if (robotUnder.mesh.parent) robotUnder.mesh.parent.remove(robotUnder.mesh); robotUnder.mesh.geometry.dispose(); robotUnder.mat.dispose(); if (robotUnder.tex) robotUnder.tex.dispose(); }
      for (const m of Object.values(robotMat)) m.dispose();
    },
  };
}
