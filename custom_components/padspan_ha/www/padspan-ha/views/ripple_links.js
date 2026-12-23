// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Ripple's radio links on the Atlas (#108, the link overlay). The backend says, for each pair of Ripple switches a
// line runs between, where its two ends are on the map and the rooms the straight line crosses (ripple.py links,
// padspan_ha/ripple_links); this module only draws them, as the flat map's underlay (iso_lights.js buildIsoSVG
// opts.underlay): one line a pair, bright while one of its lines senses motion (its binary sensors in Home
// Assistant, read at each drawing), faint while none does, grey and dotted while none reads; dashed where an end
// stands only at a point inside its room (its switch isn't placed on the map). Nothing on it is pressed, and nothing
// about who is where is read from it.
//
//   the switch   the ⋯ list's "Ripple's radio links" (key ripple_links, per screen, off unless ticked; offered only while
//                Ripple is read); on the classic layout Settings → Atlas → Ripple's radio links (atlas_ripple_enabled).
//                Off, nothing here is asked for or drawn.
//   createRippleLinks({fetch, hass, redraw})   {underlay(), data(), why()}: asks at most every REFRESH_MS while drawn.
//
// It asks Home Assistant only through its host (o.fetch), and imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`).catch(() => ({ t: _fill }));

/** How often the links are asked for again while they are drawn (they change when a switch is placed or Ripple's
 *  lines change; their motion is read from Home Assistant at each drawing). */
export const REFRESH_MS = 60000;
/** A link's look by its state: "on" (one of its lines senses motion), "off", "gone" (none reads). */
export const LOOK = Object.freeze({
  on: { color: "#fbbf24", width: 3.5, opacity: 0.95 },
  off: { color: "#5eead4", width: 1.6, opacity: 0.55 },
  gone: { color: "#94a3b8", width: 1.2, opacity: 0.4 },
});
const END_R_M = 0.14;      // an end's dot, in metres on the floor

/** One link's state from its line sensors' states ({entity id: {state}}): on, off, or gone (none reads). */
export function lineState(entities, states){
  let on = false, reads = false;
  for (const e of Array.isArray(entities) ? entities : []) {
    const v = states && states[e] ? states[e].state : null;
    if (v === "on") on = true;
    if (v === "on" || v === "off") reads = true;
  }
  return on ? "on" : reads ? "off" : "gone";
}

const ring = (x, y, r) => Array.from({ length: 10 }, (_v, i) => [x + r * Math.cos(i * Math.PI / 5), y + r * Math.sin(i * Math.PI / 5)]);
const at = (e) => !!e && Number.isFinite(e.x_m) && Number.isFinite(e.y_m);

/** The underlay for the links the backend drew ({links: [...]}), each in its state now: a line, dashed where an end
 *  is only near (a point inside its room) and dotted while it doesn't read, and a dot at each end (filled where placed). */
export function underlayOf(data, states){
  const out = [];
  for (const lk of (data && Array.isArray(data.links)) ? data.links : []) {
    if (!lk || lk.drawn !== true || !at(lk.a) || !at(lk.b)) continue;
    const st = lineState(lk.entities, states), L = LOOK[st];
    const near = lk.a.how === "room" || lk.b.how === "room";
    out.push({ floor_id: lk.floor_id, pts: [[lk.a.x_m, lk.a.y_m], [lk.b.x_m, lk.b.y_m]], color: L.color, width: L.width,
      opacity: L.opacity, ...(st === "gone" ? { dash: "2,5" } : near ? { dash: "7,5" } : {}) });
    for (const e of [lk.a, lk.b]) {
      out.push({ floor_id: lk.floor_id, pts: ring(e.x_m, e.y_m, END_R_M), closed: true, color: L.color, width: 1,
        fill: e.how === "placed" ? 0.9 : 0, opacity: L.opacity });
    }
  }
  return out;
}

/** Why nothing can be drawn (the ⋯ list's line, not set up), or "" while a link can be (or nothing is known yet): by
 *  the links' own whys (ripple.link_map), the one placing a switch can mend first. */
export function whyNone(data){
  const links = data && Array.isArray(data.links) ? data.links : null;
  if (!links || links.some(lk => lk && lk.drawn === true)) return "";
  if (!links.length) return t("Ripple has no links to draw yet: its link sensors come with Ripple's firmware 5.0.5 or newer.");
  const why = new Set(links.map(lk => lk && lk.why));
  if (why.has("together") && !why.has("unplaced")) return t("No Ripple link can be drawn yet: both switches of a link are in one room and neither is placed on the map, so they stand at one point. Place them on the Atlas to draw its line.");
  if (why.size === 1 && why.has("floors")) return t("No Ripple link can be drawn: the two switches of each link are on different floors, and a line is drawn only between switches on one floor.");
  return t("No Ripple link can be drawn yet: place the switches at both ends of a link on the map, or put them in a room drawn on it.");
}

export function createRippleLinks(o){
  let data = null, asked = 0, busy = false;
  const ask = () => {
    if (busy) return;
    busy = true; asked = Date.now();
    Promise.resolve().then(() => o.fetch())
      .then((d) => { if (d && Array.isArray(d.links)) data = d; }, () => {})        // a failed fetch keeps the last answer
      .then(() => { busy = false; if (typeof o.redraw === "function") o.redraw(); });
  };
  return {
    /** The underlay to draw now (asks again once REFRESH_MS has passed). */
    underlay(){
      if (Date.now() - asked > REFRESH_MS) ask();
      const h = typeof o.hass === "function" ? o.hass() : null;
      return underlayOf(data, h && h.states);
    },
    data: () => data,
    why: () => whyNone(data),
  };
}
