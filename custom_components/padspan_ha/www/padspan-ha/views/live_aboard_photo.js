// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Live Aboard, the 3D house (docs/IDEA_ATLAS_3D_HOUSE.md, "From a photo"):
// a piece of furniture from a photo, read by the customer's own Home
// Assistant AI Task (P3). The Furnish tab opens it with photoFlow(ctx)
// (contracts §4) in a container of its own, and it resolves
// {recipe, details} for the tab's draft, or null.
//
//   check     which AI Task reads photos (house3d_from_photo, no photo).
//             None set up: what is needed (Home Assistant 2025.8 or newer,
//             an AI Task chosen in Settings → 3D house), and Build instead.
//   pick      what it is (or "let the AI say"), take or pick a photo, the
//             tip to get a tape measure, a door frame or a standard chair in
//             the shot, and which AI Task will read it: a cloud one means the
//             photo leaves the house. The photo is made smaller here first,
//             which also drops what the camera wrote into it (its location
//             among it), and it is sent only when Read it is pressed.
//   reading   one call. Nothing keeps the photo, here or on the server.
//   failed    the plain "couldn't read it", then Build with the kind picked,
//             a box, or try again.
//   measure   one real measurement (the owner's choice 9): the AI's own size is
//             taken only when it was sure (something of known size was in
//             the shot); otherwise type one size, usually the width, or keep
//             the builder's, and the other two follow the photo's
//             proportions.
//
// photoMachine is the flow without a page (tests/js/live_aboard_photo.mjs
// runs it); photoFlow draws it. Shared with the people screen
// (live_aboard_people.js): the photo shrink, the AI Task note, the styles.

// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own, the English with its
// {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, currentLanguage } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, currentLanguage: () => "en" }));
const CMD = "padspan_ha/house3d_from_photo";
const GROUPS = ["furniture", "device"];
const BOX = "other";
export const DIMS = [["width_m", "Width"], ["depth_m", "Depth"], ["height_m", "Height"]];
/** DIMS in the panel's language, and a name inside a sentence: lower case in English, as it is in every other language. */
export const dimWords = () => [["width_m", t("Width")], ["depth_m", t("Depth")], ["height_m", t("Height")]];
const low = (s) => (currentLanguage() === "en" ? String(s).toLowerCase() : String(s));
// 1024 px (was 1280, 2026-10-31): the AI reads it in ~8 s instead of ~10.6 s, and nothing it is
// asked needs finer detail (kind, colours, rough sizes, a figure; no text is read off a tag or receiver).
export const PHOTO_MAX_PX = 1024;
const NEEDS = () => t("Reading photos needs Home Assistant 2025.8 or newer, with an AI Task that can read pictures (one with a vision model), chosen in Settings → AI.");

export const errText = (e) => String((e && (e.message || e.code)) || e || t("Something went wrong."));
// The answer came from the backup AI Task (Settings → AI): the main one was away.
export const BACKUP_NOTE = "Read by the backup AI task.";
/** BACKUP_NOTE in the panel's language. */
export const backupNote = () => t("Read by the backup AI task.");
const m2 = (v) => `${Number(v).toFixed(2)} m`;

/** The kinds a photo can be read as, in the Build menu's order: [{kind, name}]. */
export function photoKinds(F, groups = GROUPS){
  const menu = Array.isArray(F.FURNITURE_KINDS) ? F.FURNITURE_KINDS : [];
  const all = [...menu, ...Object.keys(F.FURNITURE || {}).filter(k => !menu.includes(k))];
  return all.filter(k => k !== BOX && groups.includes(F.FURNITURE[k]?.group))
    .map(k => ({ kind: k, name: F.FURNITURE[k].name || k }));
}

/** Which AI Task reads the photo, and whether the photo leaves the house;
 *  with a backup AI Task set (info.backup), the backup's too: it reads
 *  whenever the main one is away (ws_house3d_photo.ask_ai). */
export function aiNote(info){
  const name = (info && info.name) || t("The AI Task");
  // Each sentence whole, about "it" (the task named) or "that one" (the backup).
  const whereOf = (local, that = false) => (local === true
    ? (that ? t("That one runs in your home, so the photo stays in the house.") : t("It runs in your home, so the photo stays in the house."))
    : local === false
      ? (that ? t("That one runs in the cloud: the photo leaves the house for that service.") : t("It runs in the cloud: the photo leaves the house for that service."))
      : (that ? t("If that one runs in the cloud, the photo leaves the house for that service.") : t("If it runs in the cloud, the photo leaves the house for that service.")));
  const bk = info && info.backup ? (info.backup_name || info.backup) : null;
  if (bk && info.main_away) return t("The main AI Task is away, so the backup, {backup}, will read the photo.", { backup: bk }) + " " + whereOf(info.backup_local) + " " + t("PadSpan never keeps the photo.");
  const also = bk ? " " + t("If it's away, the backup, {backup}, reads it instead.", { backup: bk }) + " " + whereOf(info.backup_local, true) : "";
  return t("{name} will read the photo.", { name }) + " " + whereOf(info && info.local) + also + " " + t("PadSpan never keeps the photo.");
}

/** Whether a photo could leave the house: the main AI Task, or a backup that could read it, not local. */
export const mayLeave = (info) => !!info && (info.local !== true || (!!info.backup && info.backup_local !== true));

/** The AI's own size is taken only when it was sure and gave all three. */
export function sizeTrusted(size){
  return !!size && size.confidence === "high"
    && DIMS.every(([d]) => typeof size[d] === "number" && Number.isFinite(size[d]) && size[d] > 0);
}

/** One real measurement: `dim` is `value` metres (none: the builder's own
 * size for it), and the other two follow the photo's proportions (where the
 * photo gave none, the builder's). Clamped the builders' way. */
export function measured(F, recipe, size, dim, value){
  const def = F.defaultRecipe(recipe.kind);
  const base = {};
  for (const [d] of DIMS) base[d] = typeof size?.[d] === "number" && size[d] > 0 ? size[d] : def[d];
  const v = typeof value === "number" && Number.isFinite(value) && value > 0 ? value : def[dim];
  const k = v / base[dim];
  const out = { ...recipe };
  for (const [d] of DIMS) out[d] = Math.round((d === dim ? v : base[d] * k) * 1000) / 1000;   // to the millimetre
  return F.clampRecipe(out);
}

/** A typed size: "2.1", "2,1", "210 cm", "2.1 m" → metres, or null. */
export function readSize(text){
  const t = String(text ?? "").trim().toLowerCase().replace(",", ".");
  const mm = /^(\d+(?:\.\d+)?)\s*(m|cm|mm)?$/.exec(t);
  if (!mm) return null;
  const v = Number(mm[1]) / ({ cm: 100, mm: 1000 }[mm[2]] || 1);
  return Number.isFinite(v) && v > 0 ? v : null;
}

/** The furniture photo flow, without a page. Each call to read() sends the
 * photo once; nothing else ever sends it. */
export function photoMachine({ F, callWS }){
  const m = {
    step: "check", info: null, kind: null, photo: null, answer: null, error: null,
    recipe: null, details: null,
    async check(){
      try { m.info = await callWS({ type: CMD, target: "furniture" }); }
      catch (e) { m.info = { ready: false, message: errText(e) }; }
      m.step = m.info && m.info.ready ? "pick" : "noai";
      return m.step;
    },
    choose(kind){ m.kind = kind && F.FURNITURE[kind] && kind !== BOX ? kind : null; },
    setPhoto(b64){ m.photo = typeof b64 === "string" && b64 ? b64 : null; },
    canRead(){ return (m.step === "pick" || m.step === "failed") && !!m.photo; },
    async read(){
      if (!m.canRead()) return m.step;
      m.step = "reading";
      m.error = null;
      const msg = { type: CMD, target: "furniture", photo: m.photo };
      if (m.kind) msg.kind = m.kind;
      let out;
      try { out = await callWS(msg); }
      catch (e) { out = { ok: false, reason: e && e.code === "no_ai_task" ? "no_ai_task" : "error", message: errText(e) }; }
      m.answer = out || { ok: false, reason: "error" };
      if (m.answer.ok && m.answer.recipe) {
        m.recipe = m.answer.recipe;
        m.details = m.answer.details || null;
        m.step = "measure";
      } else {
        m.error = m.answer.message || t("Couldn't read it. Build it with the sliders instead.");
        if (m.answer.reason === "no_ai_task") { m.info = { ready: false, message: m.error }; m.step = "noai"; }
        else m.step = "failed";
        if (!m.kind && m.answer.kind && F.FURNITURE[m.answer.kind]) m.kind = m.answer.kind;
      }
      return m.step;
    },
    retry(){ if (m.step === "failed") m.step = "pick"; },
    accept(){
      if (m.step !== "measure" || !sizeTrusted(m.answer.size)) return null;
      m.step = "done";
      return m.result();
    },
    measure(dim, value){
      if (m.step !== "measure" || !DIMS.some(([d]) => d === dim)) return null;
      if (value !== null && !(typeof value === "number" && value > 0)) return null;
      m.recipe = measured(F, m.answer.recipe, m.answer.size, dim, value);
      m.step = "done";
      return m.result();
    },
    /** Build instead: the builder's own piece, or a box when there is no kind. */
    build(kind){
      m.recipe = F.defaultRecipe(kind && F.FURNITURE[kind] ? kind : BOX);
      m.details = null;
      m.step = "done";
      return m.result();
    },
    result(){ return m.step === "done" ? { recipe: m.recipe, details: m.details } : null; },
    drop(){ m.photo = null; },
  };
  return m;
}

// ── the page ─────────────────────────────────────────────────────────────────

export const CSS = `
.la3d-pflow{display:flex;flex-direction:column;gap:12px;padding:14px;max-width:560px;box-sizing:border-box;
  color:var(--primary-text-color,#e8eaed);background:var(--card-background-color,#1f2327);border-radius:12px;
  font-size:14px;line-height:1.45}
.la3d-pflow h3{margin:0;font-size:17px;font-weight:600}
.la3d-pflow p{margin:0}
.la3d-pflow .muted{color:var(--secondary-text-color,#9aa3ab);font-size:13px}
.la3d-pflow .note{padding:8px 10px;border-radius:8px;background:rgba(127,151,173,.14);font-size:13px}
.la3d-pflow .warn{padding:8px 10px;border-radius:8px;background:rgba(245,158,11,.16);font-size:13px}
.la3d-pflow .row{display:flex;flex-wrap:wrap;gap:8px;align-items:center}
.la3d-pflow button{font:inherit;padding:8px 14px;border-radius:8px;border:1px solid rgba(255,255,255,.18);
  background:rgba(255,255,255,.06);color:inherit;cursor:pointer;min-height:38px}
.la3d-pflow button.go{background:var(--primary-color,#03a9f4);border-color:transparent;color:#fff;font-weight:600}
.la3d-pflow button:disabled{opacity:.4;cursor:default}
.la3d-pflow select,.la3d-pflow input[type=text],.la3d-pflow input[type=number]{box-sizing:border-box;font:inherit;padding:7px 9px;border-radius:8px;
  border:1px solid rgba(255,255,255,.2);background:rgba(0,0,0,.18);color:inherit;min-height:36px;max-width:100%}
.la3d-pflow label{display:flex;gap:8px;align-items:center}
.la3d-pflow .shot{max-width:100%;max-height:240px;border-radius:8px;align-self:flex-start;object-fit:contain}
.la3d-pflow .swatch{display:inline-block;width:22px;height:22px;border-radius:6px;border:1px solid rgba(255,255,255,.3)}
.la3d-pflow .file{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none}
.la3d-pflow .busy{display:inline-block;width:14px;height:14px;border-radius:50%;border:2px solid currentColor;
  border-right-color:transparent;animation:la3dspin .9s linear infinite;vertical-align:-2px;margin-right:6px}
@keyframes la3dspin{to{transform:rotate(360deg)}}
@media (prefers-reduced-motion: reduce){.la3d-pflow .busy{animation:none}}
`;

/** The flow's styles, in the flow's own container: the panel draws inside a
 *  shadow root, where styles in the page's head never reach. */
export function addCss(target, css = CSS){
  const s = document.createElement("style");
  s.textContent = css;
  target.appendChild(s);
}

/** A small element: el("button", {class: "go", onclick}, "Read it"). */
export function el(tag, attrs, ...kids){
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (k === "class") n.className = v;
    else if (k === "value" || k === "checked") n[k] = v;
    else n.setAttribute(k, v === true ? "" : String(v));
  }
  for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) n.append(c);
  return n;
}

/** Two buttons for one photo: Take (the camera) and Pick (the library). */
export function photoButtons(onFile){
  const take = el("input", { type: "file", accept: "image/*", capture: "environment", class: "file" });
  const pick = el("input", { type: "file", accept: "image/*", class: "file" });
  for (const i of [take, pick]) i.addEventListener("change", () => { const f = i.files && i.files[0]; i.value = ""; if (f) onFile(f); });
  return el("div", { class: "row" }, take, pick,
    el("button", { onclick: () => take.click() }, t("Take a photo")),
    el("button", { onclick: () => pick.click() }, t("Pick a photo")));
}

/** A photo made smaller (≤ PHOTO_MAX_PX on its long side) as a JPEG, which
 * also leaves out what the camera wrote into the file (where it was taken
 * among it): {b64, url}. Throws a plain message when it can't be opened. */
export async function shrinkPhoto(file, max = PHOTO_MAX_PX){
  let src;
  try {
    src = await createImageBitmap(file, { imageOrientation: "from-image" });
  } catch {
    src = await new Promise((ok, no) => {
      const u = URL.createObjectURL(file);
      const img = new Image();
      img.onload = () => { URL.revokeObjectURL(u); ok(img); };
      img.onerror = () => { URL.revokeObjectURL(u); no(new Error(t("This photo can't be opened here. Take a new one, or pick a JPEG or PNG."))); };
      img.src = u;
    });
  }
  const w = src.width || src.naturalWidth, h = src.height || src.naturalHeight;
  const k = Math.min(1, max / Math.max(w, h, 1));
  const cv = document.createElement("canvas");
  cv.width = Math.max(1, Math.round(w * k));
  cv.height = Math.max(1, Math.round(h * k));
  cv.getContext("2d").drawImage(src, 0, 0, cv.width, cv.height);
  if (typeof src.close === "function") src.close();
  const url = cv.toDataURL("image/jpeg", 0.85);
  return { b64: url.slice(url.indexOf(",") + 1), url };
}

function kindSelect(kinds, value, first){
  return el("select", { "aria-label": t("What it is") },
    el("option", { value: "" }, first),
    kinds.map(k => { const o = el("option", { value: k.kind }, k.name); if (k.kind === value) o.selected = true; return o; }));
}

export async function photoFlow(ctx){
  const F = ctx.recipeTools;
  const call = ctx.callWS || ctx.wsCall;
  const m = photoMachine({ F, callWS: call });
  const kinds = photoKinds(F);
  const root = el("div", { class: "la3d-pflow la3d-photo" });
  ctx.el.replaceChildren(root);
  addCss(ctx.el);
  let shot = null;          // the shrunk photo's data URL, for the preview only
  let fileErr = "";

  return new Promise((resolve) => {
    let over = false;
    const finish = (v) => {
      if (over) return;
      over = true;
      m.drop();
      shot = null;
      ctx.el.replaceChildren();
      resolve(v);
    };
    const nameOf = (k) => (k && F.FURNITURE[k] && F.FURNITURE[k].name) || t("piece");
    const cancel = () => el("button", { onclick: () => finish(null) }, t("Cancel"));

    const buildRow = (label) => {
      const sel = kindSelect(kinds, m.kind, t("A box"));
      return el("div", { class: "row" }, sel, el("button", { class: "go", onclick: () => finish(m.build(sel.value || null)) }, label));
    };

    const screens = {
      check: () => [el("h3", {}, t("From a photo")), el("p", { class: "muted" }, el("span", { class: "busy" }), t("Checking which AI Task reads photos…")), el("div", { class: "row" }, cancel())],
      noai: () => [
        el("h3", {}, t("Reading photos isn't set up")),
        el("p", {}, m.info && m.info.message ? m.info.message : NEEDS()),
        el("p", {}, t("Build it with the sliders instead:")),
        buildRow(t("Build")),
        el("div", { class: "row" }, cancel()),
      ],
      pick: () => {
        const sel = kindSelect(kinds, m.kind, t("Not sure: let the AI say"));
        sel.addEventListener("change", () => m.choose(sel.value || null));
        const read = el("button", { class: "go", disabled: !m.canRead(), onclick: () => { const p = m.read(); draw(); p.then(draw); } }, t("Read it"));
        return [
          el("h3", {}, t("From a photo")),
          el("label", {}, t("What is it?"), sel),
          el("p", { class: "muted" }, t("For the size, get a tape measure, a door frame or a standard chair in the shot.")),
          photoButtons(async (file) => {
            fileErr = "";
            try { const p = await shrinkPhoto(file); m.setPhoto(p.b64); shot = p.url; }
            catch (e) { m.setPhoto(null); shot = null; fileErr = errText(e); }
            draw();
          }),
          shot ? el("img", { class: "shot", src: shot, alt: t("The photo to read") }) : null,
          fileErr ? el("p", { class: "warn" }, fileErr) : null,
          el("p", { class: "note" }, aiNote(m.info)),
          el("div", { class: "row" }, read, cancel()),
        ];
      },
      reading: () => [
        el("h3", {}, t("Reading the photo")),
        el("p", {}, el("span", { class: "busy" }), t("{task} is reading it. On a home computer this can take a minute or two.", { task: (m.info && m.info.name) || t("The AI Task") })),
        el("div", { class: "row" }, cancel()),
      ],
      failed: () => [
        el("h3", {}, t("Couldn't read it")),
        el("p", {}, m.error),
        m.kind ? el("div", { class: "row" }, el("button", { class: "go", onclick: () => finish(m.build(m.kind)) }, t("Build a {name} instead", { name: low(nameOf(m.kind)) }))) : buildRow(t("Build")),
        el("div", { class: "row" },
          el("button", { onclick: () => finish(m.build(null)) }, t("Use a box")),
          el("button", { onclick: () => { m.retry(); draw(); } }, t("Try again")),
          cancel()),
      ],
      measure: () => measureScreen(),
    };

    function measureScreen(){
      const a = m.answer, size = a.size || {};
      const r = a.recipe;
      const read = DIMS.every(([d]) => typeof size[d] === "number")
        ? t("The photo reads about {size} (width × depth × height).", { size: DIMS.map(([d]) => m2(size[d])).join(" × ") })
        : t("The photo didn't give its size.");
      const which = el("select", { "aria-label": t("Which size") }, dimWords().map(([d, label]) => el("option", { value: d }, label)));
      const box = el("input", { type: "text", inputmode: "decimal", placeholder: "e.g. 2.1 or 210 cm", "aria-label": t("The size, in metres"), size: 14 });
      const msg = el("p", { class: "warn", hidden: true });
      const def = F.defaultRecipe(r.kind);
      const keep = el("button", { onclick: () => finish(m.measure(which.value, null)) }, "");
      const sayKeep = () => { keep.textContent = t("Keep the builder's {dim}: {size}", { dim: low(dimWords().find(([d]) => d === which.value)[1]), size: m2(def[which.value]) }); };
      which.addEventListener("change", sayKeep);
      sayKeep();
      const use = () => {
        const v = readSize(box.value);
        if (v === null) { msg.hidden = false; msg.textContent = t("Type a size in metres, like 2.1 (or 210 cm)."); return; }
        finish(m.measure(which.value, v));
      };
      box.addEventListener("keydown", (e) => { if (e.key === "Enter") use(); });
      const trusted = sizeTrusted(size);
      return [
        el("h3", {}, t("It looks like a {name}", { name: low(nameOf(r.kind)) })),
        el("div", { class: "row" }, (r.colors || []).map(c => el("span", { class: "swatch", title: c, style: `background:${c}` })),
          a.details && a.details.title ? el("span", { class: "muted" }, a.details.title) : null),
        el("p", {}, read),
        a.by_backup ? el("p", { class: "muted" }, backupNote()) : null,
        trusted ? el("p", { class: "note" }, t("It was measured against something of known size in the shot.")) : null,
        trusted ? el("div", { class: "row" }, el("button", { class: "go", onclick: () => finish(m.accept()) }, t("Use these sizes"))) : null,
        el("p", {}, trusted ? t("Or type one real size:") : t("Type one real size (usually the width). The other two follow the photo.")),
        el("div", { class: "row" }, which, box, el("button", { class: trusted ? "" : "go", onclick: use }, t("Use this size"))),
        msg,
        el("div", { class: "row" }, keep, cancel()),
      ];
    }

    function draw(){
      if (over) return;
      root.replaceChildren(...screens[m.step]().filter(Boolean));
    }

    draw();
    m.check().then(draw);
  });
}
