// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The visitors in the house now, on the Atlas (the owner, 2026-12-13: "It's a
// visitor, maybe list visitors on atlas in the lower left corner"). In the
// map's lower left corner, flat and in 3D, wall screens included, on a house
// with Guests on (guest_tags.py; the host hands this card only then), whether
// Show people is on or not: each visitor whose tag is here, by name, and the
// room they are in. Nothing at all while no one is visiting.
//
// Read from padspan_ha/guests_here (ws_guests.py) every POLL_S while a screen
// shows it, never while the page is hidden; a failed read keeps what is shown
// until FAILS in a row, then hides it. Laid out as the robot vacuum's card
// (robovac_atlas.js) is at the lower right: the same glass, the same foot (a
// wall's scene row, Live Aboard's bar), pinned to the panel's corner when the
// map's foot is below the screen, and scaled up on a wall.
//
// createVisitorsCard({read}) -> {node({on, wall, foot, pin, left}), stop()}:
// node() hands the same element every time (null while not on). left: how far
// the map's rail reaches over the corner, in px (the card starts past it).

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill }));

export const POLL_S = 15;
const FAILS = 3;

// The overlay family's look (robovac_atlas.js C): glass, the normal border, the popover shadow; over the map at
// z-index 4, under Live Aboard's menus (5), above a wall's scene row (3). A visitor's name in the guest amber, the
// colour of a guest's ring on the map (iso_lights.js).
const C = {
  wrap: "position:absolute;left:12px;z-index:4;box-sizing:border-box;max-width:calc(100% - 24px);pointer-events:none",
  card: "box-sizing:border-box;min-width:140px;max-width:260px;max-height:40vh;overflow:auto;"
    + "padding:8px 12px 10px;border-radius:14px;background:rgba(6,14,9,.95);border:1px solid rgba(120,190,155,.26);"
    + "box-shadow:0 12px 32px rgba(0,0,0,.5);color:#e2e8f0;font:13px/1.35 Inter,system-ui,sans-serif;pointer-events:auto",
  title: "font-size:10px;font-weight:800;letter-spacing:.08em;text-transform:uppercase;color:#94a3b8;margin-bottom:4px",
  row: "display:flex;gap:8px;align-items:baseline;padding:2px 0;min-width:0",
  name: "font-weight:700;color:#fbbf24;white-space:nowrap;overflow:hidden;text-overflow:ellipsis",
  room: "font-size:12px;color:#cbd5e1;white-space:nowrap;overflow:hidden;text-overflow:ellipsis",
};

/** The visitors from a guests_here answer: each with a name, its room or null; none while Guests is off. */
export function visitorsOf(got){
  if (!got || got.enabled !== true || !Array.isArray(got.here)) return [];
  return got.here.filter(v => v && typeof v.name === "string" && v.name)
    .map(v => ({ name: v.name, room: typeof v.room === "string" && v.room ? v.room : null }));
}

export function createVisitorsCard(o = {}){
  let on = false, wall = false, foot = 0, pin = false, left = 0, list = [], timer = null, asking = false, fails = 0, drawn = "";
  const now = (v) => { try { return typeof v === "function" ? v() : v; } catch (_) { return null; } };
  const el = document.createElement("div");
  el.className = "ps-visitors-atlas";
  el.setAttribute("data-visitors-atlas", "");
  el.setAttribute("role", "group");
  el.setAttribute("aria-label", t("Visitors"));
  // The map under it neither pans, zooms nor picks a room from a press on the card.
  for (const ev of ["pointerdown", "pointerup", "click", "dblclick", "wheel", "touchstart"]) el.addEventListener(ev, (e) => { if (e && e.stopPropagation) e.stopPropagation(); });
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const hidden = () => typeof document !== "undefined" && document.hidden === true;

  function halt(){ if (timer) clearTimeout(timer); timer = null; }
  function schedule(){ halt(); timer = setTimeout(tick, 1000 * POLL_S); }
  async function tick(){
    timer = null;
    if (!on) return;
    // The page hidden (a wall's screen off, another tab): nobody is read for nobody; looked at again later.
    if (!hidden()) await readNow();
    if (on && !timer) schedule();
  }
  async function readNow(){
    if (asking || typeof o.read !== "function") return;
    asking = true;
    let got = null, ok = true;
    try { got = await o.read(); } catch (_) { ok = false; }
    asking = false;
    if (ok) { list = visitorsOf(got); fails = 0; }
    else if (++fails >= FAILS) list = [];
    draw();
  }
  function place(){
    const f = Number(now(foot)) || 0;
    el.style.bottom = `${12 + Math.max(0, f)}px`;
    // A wall's controls are scaled up for the distance, as its scene row and the robot's card are.
    if (wall) el.style.zoom = "var(--wall-ctl,var(--wall-ui,1))"; else el.style.removeProperty("zoom");
    // Past the map's rail. Its width is the page's px, and a zoomed card's own offsets are scaled by its zoom.
    let z = 1;
    try { z = wall && typeof getComputedStyle === "function" ? (parseFloat(getComputedStyle(el).zoom) || 1) : 1; } catch (_) { z = 1; }
    const l = Math.max(0, Number(now(left)) || 0) / z;
    // The map's foot below the screen (the host's pin): at the panel's bottom left, as the robot's card goes to its right.
    const pinned = now(pin) === true;
    el.style.position = pinned ? "fixed" : "absolute";
    const lx = Math.round(l);
    el.style.left = pinned ? (lx ? `calc(var(--lv-pin-l,12px) + ${lx}px)` : "var(--lv-pin-l,12px)") : `${12 + lx}px`;
  }
  function draw(){
    if (!on || !list.length) { el.style.display = "none"; drawn = ""; return; }
    const sig = JSON.stringify([list, wall]);
    if (sig === drawn) { el.style.display = ""; place(); return; }
    drawn = sig;
    el.style.cssText = C.wrap;
    place();
    while (el.firstChild) el.removeChild(el.firstChild);
    const card = mk("div", C.card);
    card.appendChild(mk("div", C.title, t("Visitors")));
    for (const v of list) {
      const row = mk("div", C.row);
      row.setAttribute("data-visitor", v.name);
      row.appendChild(mk("span", C.name, v.name));
      row.appendChild(mk("span", C.room, v.room || t("in the house")));
      card.appendChild(row);
    }
    el.appendChild(card);
  }
  function node(opts = {}){
    const was = on;
    on = opts.on === true;
    wall = opts.wall === true;
    foot = opts.foot === undefined ? 0 : opts.foot;
    pin = opts.pin === undefined ? false : opts.pin;
    left = opts.left === undefined ? 0 : opts.left;
    if (!on) { halt(); el.style.display = "none"; drawn = ""; return null; }
    if (!was) { readNow(); schedule(); }
    draw();
    return el;
  }
  // Stopped (Guests off, the page gone): what it last read goes too, so coming back never shows old visitors.
  function stop(){ on = false; halt(); list = []; fails = 0; el.style.display = "none"; drawn = ""; }
  return { node, stop };
}
