// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// "Where your house is" (2026-12-22): the card a hold on Live Aboard's
// compass opens (live_aboard.js openWhere). The owner: "why does pressing and
// holding on the compass symbol not bring up a card to set the orientation of
// the house, and also show the gps coordinates? And other related location
// info". It shows what the page already holds, read again on every sync:
//
//   North       where the top of the plan faces, in words (the reading), and
//               the setting itself (settings.fabric_bearing_deg, the way
//               down the plan points, so a plan drawn north up is 180), with
//               a stepper that turns the house as it goes. Its
//               Save is the compass's own (live_aboard.js saveNorth: the
//               host's saveNorth, then "North saved · Undo"); nothing is
//               saved until Save, and nothing else here saves.
//   GPS         Home Assistant's home (hass.config): latitude and longitude,
//               elevation, time zone, and where they are set.
//   GPS Bridge  on or off (settings.fabric_origin_lat / _lon, the server's
//               own rule: on with both set), and where it is set.
//
// On a wall screen, which anyone passing can read, the card says the home
// location is set (or not) and its time zone, never the numbers: no
// latitude, longitude or elevation, no Copy, no GPS Bridge origin (decided
// 2026-12-22).
//   The sun     as the 3D house lights it (live_aboard_house.js readSun:
//               sun.sun, else worked out from hass.config, else due south),
//               and the next sunrise and sunset sun.sun gives.
//
// A value Home Assistant doesn't have is said so, never guessed (no 0, 0).
// This file draws and reads; it calls nothing of Home Assistant's and writes
// nothing: the view (v below) does what its buttons ask.

// What is not the 3D view's own (the panel's modules) is asked for under the page's stamp, never this view's &retry=n
// (live_aboard.js _shared): one the page may not hold yet is asked for again under this file's own address.
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${_shared}`).catch(() => ({ t: _fill }));
const COMPASS = await import(`./fabric_compass.js${new URL(import.meta.url).search}`);
const { copyText } = await import(`./device_name.js${_shared}`)
  .catch(() => import(`./device_name.js${new URL(import.meta.url).search}`));

// The eight compass points, by fabric_compass.js compassPoint's number.
const POINTS = [() => t("north"), () => t("north-east"), () => t("east"), () => t("south-east"),
                () => t("south"), () => t("south-west"), () => t("west"), () => t("north-west")];
// What the bearing means, by where the top of the plan points (whole sentences: each language words them its own way).
const FACES = [() => t("The top of your plan faces north."), () => t("The top of your plan faces north-east."),
               () => t("The top of your plan faces east."), () => t("The top of your plan faces south-east."),
               () => t("The top of your plan faces south."), () => t("The top of your plan faces south-west."),
               () => t("The top of your plan faces west."), () => t("The top of your plan faces north-west.")];

const num = (v) => (v === null || v === undefined || v === "" || !Number.isFinite(Number(v)) ? null : Number(v));
/** A bearing as shown: whole degrees, or one place where it has them (a spun needle's); 359.96 is 0. */
const shown = (b) => COMPASS.normBearing(Math.round(COMPASS.normBearing(b) * 10) / 10);
export const degrees = (b) => `${shown(b)}°`;
/** A number as shown, whole (null: none): what a part's drawing depends on. */
const whole = (v) => (num(v) === null ? null : Math.round(num(v)));
/** Where the top of the plan points, in words, for a bearing. */
export const facesWords = (b) => FACES[COMPASS.compassPoint(COMPASS.azimuthOf([0, -1], b))]();
/** A compass direction (degrees clockwise from true north) as a word. */
export const pointWord = (az) => POINTS[COMPASS.compassPoint(az)]();

/** Home Assistant's home, {lat, lon}, or null where it has none (0, 0 is none: no house is there). */
export function homeOf(config){
  const lat = num(config && config.latitude), lon = num(config && config.longitude);
  return lat === null || lon === null || (lat === 0 && lon === 0) ? null : { lat, lon };
}
/** The GPS Bridge's origin, {lat, lon}, or null while it is off (both set: device_tracker.py's own rule). */
export function bridgeOf(settings){
  const lat = num(settings && settings.fabric_origin_lat), lon = num(settings && settings.fabric_origin_lon);
  return lat === null || lon === null ? null : { lat, lon };
}
export const coords = (p) => `${p.lat.toFixed(6)}, ${p.lon.toFixed(6)}`;

/** A time sun.sun gives (ISO), in the house's time zone: "Tue 08:04". Null when it isn't one. */
export function sunTime(iso, tz){
  const d = new Date(iso);
  if (!iso || !Number.isFinite(d.getTime())) return null;
  const o = { weekday: "short", hour: "numeric", minute: "2-digit" };
  try { return d.toLocaleString([], tz ? { ...o, timeZone: tz } : o); } catch (_) { return d.toLocaleString([], o); }
}

const CSS = `
.la3d-where{position:absolute;left:10px;top:70px;z-index:5;box-sizing:border-box;width:min(600px,calc(100% - 20px));
  max-height:calc(100% - 136px);display:flex;flex-direction:column;border-radius:14px;background:rgba(6,14,9,.95);
  border:1px solid rgba(120,190,155,.26);box-shadow:0 12px 32px rgba(0,0,0,.5);color:#e2e8f0;font:13px/1.4 system-ui,"Segoe UI",Roboto,sans-serif}
.la3d.la3d-narrow .la3d-where{max-height:calc(100% - 124px)}
.la3d.la3d-bare .la3d-where{opacity:0;visibility:hidden;pointer-events:none}
.la3d-where .la3d-whead{display:flex;align-items:center;gap:8px;padding:10px 8px 4px 14px}
.la3d-where .la3d-whead b{flex:1;font-size:15px}
.la3d-where button{all:unset;box-sizing:border-box;cursor:pointer}
.la3d-where button:focus-visible,.la3d-where a:focus-visible{outline:2px solid #52b788;outline-offset:1px}
.la3d-where .la3d-wx{min-width:40px;height:40px;border-radius:10px;text-align:center;font-size:18px;line-height:40px;color:#94a3b8}
.la3d-where .la3d-wx:hover{background:rgba(255,255,255,.08);color:#e2e8f0}
.la3d-where .la3d-wbody{overflow:auto;padding:0 14px 12px;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;columns:2 240px;column-gap:24px}
.la3d-where section{break-inside:avoid;padding:2px 0 10px}
.la3d-where section > i{display:block;font-style:normal;padding:6px 0 4px;font-size:11px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:#7fb79a}
.la3d-where p{margin:3px 0}
.la3d-where .la3d-wbig{font-size:17px;font-weight:700;color:#f3f6f4;margin:0}
.la3d-where .la3d-wnote{font-size:12px;color:#94a3b8}
.la3d-where .la3d-wwarn{color:#fde68a}
.la3d-where dl{display:grid;grid-template-columns:auto 1fr;gap:2px 12px;margin:4px 0 0}
.la3d-where dt{color:#94a3b8}
.la3d-where dd{margin:0}
.la3d-where .la3d-wcoord{font:600 14px ui-monospace,SFMono-Regular,Consolas,monospace;-webkit-user-select:text;user-select:text}
.la3d-where .la3d-wcopy{margin-left:8px;padding:3px 10px;border-radius:8px;font-size:12px;font-weight:700;color:#a7f3d0;
  border:1px solid rgba(120,190,155,.26)}
.la3d-where .la3d-wcopy:hover{border-color:rgba(120,190,155,.45)}
.la3d-where .la3d-wstep{display:flex;align-items:center;gap:4px;margin-top:8px}
.la3d-where .la3d-wstep button{min-width:40px;height:36px;border-radius:9px;text-align:center;line-height:34px;font-weight:700;
  border:1px solid rgba(120,190,155,.26);background:rgba(82,183,136,.08)}
.la3d-where .la3d-wstep button:hover{background:rgba(82,183,136,.22);border-color:rgba(120,190,155,.45)}
.la3d-where .la3d-wstep input{width:74px;height:36px;box-sizing:border-box;padding:4px 8px;border-radius:9px;border:1px solid #2d4a38;
  background:#071008;color:#e2e8f0;font:600 14px system-ui,sans-serif;text-align:center}
.la3d-where .la3d-wact{display:flex;gap:8px;margin-top:8px}
.la3d-where .la3d-wact[hidden]{display:none}
.la3d-where .la3d-wsave{padding:8px 14px;border-radius:9px;font-weight:700;background:#2d6a4f;border:1px solid #52b788}
.la3d-where .la3d-wsave[aria-disabled="true"]{opacity:.5;cursor:default}
.la3d-where .la3d-wcancel{padding:8px 12px;border-radius:9px;font-weight:700;color:#94a3b8}
.la3d-where .la3d-wcancel:hover{background:rgba(255,255,255,.08);color:#e2e8f0}
.la3d-where a{display:inline-block;margin-top:4px;color:#a7f3d0;font-size:13px;text-decoration:underline;cursor:pointer}
:host([data-wall]) .la3d-where{zoom:var(--wall-ctl,var(--wall-ui,1))}`;

/**
 * The card, built off the page: the view puts .el in its element, and takes
 * it out with .remove(). v = {
 *   guard(fn)     the view's (a throw falls back to the flat Atlas, counted)
 *   wall          a wall screen: whether a location is set, never its numbers
 *   north()       {now: the bearing drawn, preview: the one being tried or
 *                 null, canSave: north can be saved here (the host hands a
 *                 Save, and this is an administrator or Enhanced security
 *                 is off): else no stepper and no Save}
 *   preview(b)    try bearing b on the house; nothing is saved
 *   save()        → Promise<boolean>: the compass's Save of the bearing tried
 *   revert()      put north back as saved, the card staying open
 *   close()       close the card (an unsaved north put back)
 *   config()      hass.config, or null
 *   states()      hass.states, or null
 *   sun()         {azimuth, elevation, source: "sun" | "computed" | "default"}: the 3D house's light
 *   settings()    the settings the view has (the GPS Bridge's origin), or null
 *   goHa          null, or fn(): Home Assistant's General settings, where its home is set
 *   goBridge      null, or fn(): Settings → Tracking → GPS Bridge
 *   count(word)   the opt-in report (house3d_compass:<word>)
 * }
 * Returns {el, first (what takes the keyboard), sync(), remove()}.
 */
export function createWhereCard(v){
  const doc = typeof document !== "undefined" ? document : null;
  const d = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
  const stop = (e) => { if (e && e.stopPropagation) e.stopPropagation(); };
  const on = (n, ev, fn) => n.addEventListener(ev, v.guard((e) => { stop(e); fn(e); }));
  const button = (cls, text, title, fn) => {
    const b = d("button", cls, text);
    b.type = "button";
    if (title) { b.title = title; b.setAttribute("aria-label", title); }
    on(b, "click", fn);
    return b;
  };
  const link = (text, title, fn) => {
    const a = d("a", null, text);
    a.href = "#";
    a.title = title;
    on(a, "click", (e) => { if (e.preventDefault) e.preventDefault(); fn(); });
    return a;
  };
  const section = (key, head) => { const s = d("section"); s.setAttribute("data-where", key); s.appendChild(d("i", null, head)); return s; };

  const box = d("div", "la3d-where");
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-label", t("Where your house is"));
  box.setAttribute("data-la3d-where", "");
  // A press, a wheel or a key in it is the card's, never the house's (a key typed in its field is no walk).
  for (const ev of ["pointerdown", "pointerup", "wheel", "dblclick", "contextmenu", "keydown", "keyup"]) box.addEventListener(ev, stop);
  const css = d("style");
  css.textContent = CSS;
  const head = d("div", "la3d-whead");
  head.appendChild(d("b", null, t("Where your house is")));
  const x = button("la3d-wx", "✕", t("Close"), () => v.close());
  head.appendChild(x);
  const body = d("div", "la3d-wbody");
  box.append(css, head, body);

  // ── North ──
  // The reading is where the top of the plan faces; the setting's number is the way down the plan points (a plan
  // drawn north up is 180), so it is named for what it is, never "North 180°".
  const north = section("north", t("North"));
  const faces = d("p", "la3d-wbig"), setting = d("p", "la3d-wnote"), tried = d("p", "la3d-wnote la3d-wwarn", t("Not saved yet: the house shows it, Save keeps it."));
  north.append(faces, setting);
  let field = null, act = null, saveBtn = null, editing = false;
  if (v.north().canSave) {
    const step = d("div", "la3d-wstep");
    const by = (n) => () => v.preview(Math.round(v.north().now) + n);
    field = d("input");
    // Any step: a spun needle's bearing has one decimal place, which step="1" would mark invalid.
    field.type = "number"; field.step = "any"; field.min = "0"; field.max = "359.9";
    field.setAttribute("aria-label", t("North setting"));
    field.addEventListener("focus", () => { editing = true; });
    field.addEventListener("blur", v.guard(() => { editing = false; sync(); }));
    on(field, "input", () => { const b = num(field.value); if (b !== null) v.preview(b); });
    on(field, "keydown", (e) => { if (e.key === "Enter") save(); });
    step.append(button(null, "−10", t("Bearing minus 10°"), by(-10)), button(null, "−1", t("Bearing minus 1°"), by(-1)), field,
                d("span", "la3d-wnote", "°"),
                button(null, "+1", t("Bearing plus 1°"), by(1)), button(null, "+10", t("Bearing plus 10°"), by(10)));
    act = d("div", "la3d-wact");
    saveBtn = button("la3d-wsave", t("Save north"), t("Keep north at this bearing"), () => save());
    act.append(saveBtn, button("la3d-wcancel", t("Cancel"), t("Put north back"), () => v.revert()));
    north.append(step, tried, act, d("p", "la3d-wnote", t("Or press the compass and drag round it: the shadows turn with it, so north can be lined up with the real ones.")));
  } else {
    north.append(tried, d("p", "la3d-wnote", t("North can't be saved from here")));
  }
  let saving = false;
  function save(){
    if (saving || v.north().preview === null) return;
    saving = true;
    if (saveBtn) saveBtn.setAttribute("aria-disabled", "true");
    Promise.resolve(v.save()).catch(() => false).then(v.guard(() => { saving = false; sync(); }));
  }

  // ── Home Assistant's location ──
  const gps = section("gps", t("Home Assistant's location"));
  const gpsBody = d("div");
  gps.appendChild(gpsBody);
  const where = t("It is set in Home Assistant → Settings → System → General.");
  if (v.goHa) gps.appendChild(link(t("Set it in Home Assistant ›"), t("Open Home Assistant → Settings → System → General"), () => { v.count("go_ha"); v.goHa(); }));
  else gps.appendChild(d("p", "la3d-wnote", where));

  // ── the GPS Bridge ──
  const bridge = section("bridge", t("GPS Bridge"));
  const bridgeBody = d("p");
  bridge.appendChild(bridgeBody);
  if (v.goBridge) bridge.appendChild(link(t("Settings → Tracking → GPS Bridge ›"), t("Open Settings → Tracking → GPS Bridge"), () => { v.count("go_bridge"); v.goBridge(); }));
  else bridge.appendChild(d("p", "la3d-wnote", t("It is set in Settings → Tracking → GPS Bridge.")));

  // ── the sun ──
  const sun = section("sun", t("The sun now"));
  const sunBody = d("div");
  sun.appendChild(sunBody);

  body.append(north, gps, bridge, sun);

  // What each part was last drawn from: the view syncs on every frame its light changes (a touch's glow fading
  // back, live_aboard.js drawSun), so a part is drawn again only when what it shows changed.
  const drawn = {};
  const changed = (part, ...from) => { const k = JSON.stringify(from); if (drawn[part] === k) return false; drawn[part] = k; return true; };
  /** Everything as it is now: a poll, a preview, a Save or its Undo. The field is left alone while it is typed in. */
  function sync(){
    const n = v.north(), b = n.now;
    if (changed("north", b, n.preview === null, saving)) {
      faces.textContent = facesWords(b);
      setting.textContent = t("North setting: {deg}", { deg: degrees(b) });
      tried.hidden = n.preview === null;
      if (act) act.hidden = n.preview === null;
      if (saveBtn) saveBtn.setAttribute("aria-disabled", String(saving));
    }
    if (field && !editing && field.value !== String(shown(b))) field.value = String(shown(b));
    const cfg = v.config(), home = homeOf(cfg);
    if (changed("gps", home, cfg && cfg.elevation, cfg && cfg.time_zone)) paintGps(cfg, home);
    const br = bridgeOf(v.settings());
    if (changed("bridge", br)) paintBridge(br);
    const s = v.sun(), el = num(s && s.elevation), states = v.states(), a = states && states["sun.sun"] && states["sun.sun"].attributes;
    // el >= 0 too: 0.4° and -0.4° round alike, but one is above the horizon and the other below.
    if (changed("sun", whole(s && s.azimuth), whole(el), el >= 0, s && s.source, a && a.next_rising, a && a.next_setting, cfg && cfg.time_zone)) paintSun(s, states, cfg);
  }
  function paintBridge(br){
    bridgeBody.className = br && br.lat === 0 && br.lon === 0 ? "la3d-wwarn" : "";
    bridgeBody.textContent = !br ? t("Off: tracked devices report their room only, no latitude or longitude.")
      : br.lat === 0 && br.lon === 0 ? t("On, but its origin is 0, 0, which is no house's location: set it there.")
      : v.wall ? t("On: tracked devices report a latitude and longitude too.")
      : t("On: the plan's origin is at {where}, so tracked devices report a latitude and longitude too.", { where: coords(br) });
  }
  /** Home Assistant's home and its time zone; the numbers (with Copy) and the elevation only off a wall. */
  function paintGps(cfg, home){
    gpsBody.replaceChildren();
    const dl = d("dl");
    if (!home) gpsBody.appendChild(d("p", "la3d-wwarn", t("Home Assistant has no home location set.")));
    else if (v.wall) gpsBody.appendChild(d("p", null, t("Location set")));
    else {
      const row = d("p");
      const c = d("span", "la3d-wcoord", coords(home));
      const copy = button("la3d-wcopy", t("Copy"), t("Copy the latitude and longitude"), () => {
        Promise.resolve(copyText(coords(home))).catch(() => false).then(v.guard((ok) => {
          copy.textContent = ok ? t("Copied") : t("Couldn't copy: select the numbers");
          if (ok) v.count("copied");
        }));
      });
      row.append(c, copy);
      gpsBody.appendChild(row);
      const elev = num(cfg && cfg.elevation);
      dl.append(d("dt", null, t("Elevation")),
                d("dd", null, elev === null ? t("not set") : elev === 0 ? t("0 m (Home Assistant's default, so maybe never set)") : `${Math.round(elev)} m`));
    }
    const tz = cfg && typeof cfg.time_zone === "string" && cfg.time_zone ? cfg.time_zone : null;
    dl.append(d("dt", null, t("Time zone")), d("dd", null, tz || t("not set")));
    gpsBody.appendChild(dl);
  }
  function paintSun(s, states, cfg){
    sunBody.replaceChildren();
    const az = num(s && s.azimuth), el = num(s && s.elevation), src = s && s.source;
    if (az !== null && el !== null && src !== "default") {
      sunBody.appendChild(d("p", null, el >= 0
        ? t("{az} ({dir}), {el} above the horizon", { az: `${Math.round(az) % 360}°`, dir: pointWord(az), el: `${Math.round(el)}°` })
        : t("{az} ({dir}), {el} below the horizon", { az: `${Math.round(az) % 360}°`, dir: pointWord(az), el: `${Math.round(-el)}°` })));
    }
    const a = states && states["sun.sun"] && states["sun.sun"].attributes;
    const tz = cfg && typeof cfg.time_zone === "string" ? cfg.time_zone : null;
    const rise = sunTime(a && a.next_rising, tz), set = sunTime(a && a.next_setting, tz);
    if (rise || set) {
      const dl = d("dl");
      if (rise) dl.append(d("dt", null, t("Next sunrise")), d("dd", null, rise));
      if (set) dl.append(d("dt", null, t("Next sunset")), d("dd", null, set));
      sunBody.appendChild(dl);
    }
    sunBody.appendChild(d("p", "la3d-wnote", src === "sun" ? t("From Home Assistant's Sun (sun.sun): the light on the 3D house.")
      : src === "computed" ? t("Worked out from Home Assistant's location: its Sun (sun.sun) isn't on, so there are no sunrise or sunset times.")
      : t("Home Assistant has no Sun (sun.sun) and no home location, so the 3D house is lit from due south, 45° up.")));
  }
  sync();
  return {
    el: box,
    first: field || x,
    sync: v.guard(() => sync()),
    remove(){ if (box.parentNode) box.parentNode.removeChild(box); },
    state(){ return { bearing: degrees(v.north().now), faces: faces.textContent, setting: setting.textContent, field: field ? field.value : null, tried: !tried.hidden,
                      gps: gpsBody.textContent, bridge: bridgeBody.textContent, sun: sunBody.textContent,
                      links: [...box.querySelectorAll("a")].map(a => a.textContent) }; },
  };
}
