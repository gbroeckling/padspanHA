// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html

// Calibration → Walk a room (setting calibration_room_walk, on by default;
// calibration.js only loads this file while it is on). Carry the device
// picked in Setup slowly around one room for WALK_S seconds; each poll keeps
// the device's fresh RSSI from every scanner (the same capture helpers Pin &
// Listen uses). The summary and the save are room_walk.py's; rooms come
// from the fabric (model room_geometry_m), never the photo. Nothing is
// stored until the person presses Save; Discard throws the walk away.
// Its words in the panel's language (views/i18n.js; English is the key); loaded on its own (a test copies this file
// alone), the English with its {placeholders} filled.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));

export const WALK_S = 90;
const POLL_MS = 1000;
const RING_R = 52;
const RING_C = 2 * Math.PI * RING_R;

// One poll's row: {source: rssi} for each scanner with a NEW sample. `snap`: the
// snapshot the readings are from (accept ages them by it: calibration.js).
export function walkRow(perRadio, lastMap, accept, snap) {
  const row = {};
  for (const [src, info] of Object.entries(perRadio || {})) {
    if (accept(lastMap, src, info, snap)) row[src] = info.rssi;
  }
  return row;
}

export function ringSvg(frac, label) {
  const off = RING_C * (1 - Math.max(0, Math.min(1, frac)));
  return `<svg viewBox="0 0 120 120" width="140" height="140" role="img" aria-label="${label}">` +
    `<circle cx="60" cy="60" r="${RING_R}" fill="none" stroke="#1b3526" stroke-width="10"/>` +
    `<circle cx="60" cy="60" r="${RING_R}" fill="none" stroke="#52b788" stroke-width="10" stroke-linecap="round" ` +
    `stroke-dasharray="${RING_C.toFixed(1)}" stroke-dashoffset="${off.toFixed(1)}" transform="rotate(-90 60 60)"/>` +
    `<text x="60" y="68" text-anchor="middle" font-size="26" font-weight="800" fill="#e2e8f0" font-family="monospace">${label}</text>` +
    `</svg>`;
}

const LOOKS = {
  distinct: (s) => t("Stands out from {room} ({db} dB apart), the closest room.", { room: s.nearest_room, db: s.gap_db }),
  fair: (s) => t("Somewhat like {room} ({db} dB apart). Fine, but a second walk can help.", { room: s.nearest_room, db: s.gap_db }),
  similar: (s) => t("Reads much like {room} ({db} dB apart). The two may be hard to tell apart; walk closer to the walls and corners.", { room: s.nearest_room, db: s.gap_db }),
  unknown: () => t("No other room has calibration yet to compare with."),
};

// Rooms of the fabric on this floor (any floor when the plan has none set).
export function walkRooms(geometry, floorId) {
  return Object.entries(geometry || {})
    .filter(([, g]) => g && (Array.isArray(g.points_m) ? g.points_m.length >= 3 : g.cx_m != null)
      && (!floorId || !g.floor_id || g.floor_id === floorId))
    .map(([r]) => r).sort();
}

// k-NN's held-out rooms-right, before vs after: as room_walk.change_word.
export function changeWord(before, after) {
  const b = before?.knn?.rooms_right_pc, a = after?.knn?.rooms_right_pc;
  if (typeof a !== "number" || typeof b !== "number") return null;
  return a - b >= 2 ? "up" : b - a >= 2 ? "down" : "same";
}

// The person left Calibration (or its Walk tab) mid-walk: the walk stops.
export function walkLeft(ctx, cs) {
  return ctx.state.view !== "calibration" || cs.tab !== "walk";
}

export function summaryText(s) {
  const nRx = s.scanners;
  return tn(nRx, "{samples} samples from 1 receiver over {polls} polls.", "{samples} samples from {n} receivers over {polls} polls.", { samples: s.samples, polls: s.polls }) + " " +
    (LOOKS[s.looks] || LOOKS.unknown)(s);
}

export function renderWalk(ctx, el, cs, calData, h) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const w = cs._walk || (cs._walk = { phase: "idle", room: "", polls: [] });

  // The floor picked in Beacon and floor (by floor, a plan or none), else its plan's floor.
  const mapData = (ctx.state.maps?.list || []).find(m => m.id === cs.mapId) || {};
  const floorId = cs._floorId || mapData.floor_id;
  if (!cs.deviceId || !(cs._floorId || cs.mapId)) {
    wrap.appendChild(el("div", { class: "card", style: "border-color:#f59e0b" }, [
      el("div", { style: "font-size:13px;color:#f59e0b;font-weight:700" }, t("Setup required")),
      el("div", { class: "muted", style: "font-size:12px;margin-top:4px" },
        t("Pick the phone or tag you will carry, and the floor, in the Beacon and floor tab first.")),
      el("button", { class: "btn", style: "margin-top:10px", onclick: () => { cs.tab = "setup"; ctx.actions.renderRooms(); } },
        t("Go to Beacon and floor")),
    ]));
    return wrap;
  }
  const rooms = walkRooms(ctx.state.model?.room_geometry_m, floorId);
  const pts = calData.points || [];
  const walked = (room) => pts.filter(p => p.source === "room_walk" && p.room === room).length;
  const card = el("div", { class: "card" });
  wrap.appendChild(card);
  card.appendChild(el("div", { class: "h2" }, [t("Walk a room") + " ", ctx.helpers.helpBtn("calibration_walk")]));

  if (w.phase === "walking") {
    card.appendChild(el("div", { style: "font-size:13px;color:#e2e8f0;text-align:center;font-weight:600" }, t("Walking {room}", { room: w.room })));
    const ring = el("div", { style: "display:flex;justify-content:center;margin:8px 0" });
    ring.innerHTML = ringSvg(0, String(WALK_S));
    w._ringEl = ring;
    card.appendChild(ring);
    const count = el("div", { style: "font-size:11px;text-align:center;color:#78909c;font-family:monospace" }, "…");
    w._countEl = count;
    card.appendChild(count);
    card.appendChild(el("ul", { style: "font-size:12px;color:#94a3b8;line-height:1.6;margin:10px 0 0 18px;padding:0" }, [
      el("li", {}, t("Carry the phone as you usually do: in a pocket or bag, screen off.")),
      el("li", {}, t("Walk slowly along the walls and into each corner, then through the middle.")),
      el("li", {}, t("Stay in this room until the ring is full.")),
    ]));
    const stop = el("button", { class: "btn inline", style: "margin-top:12px;width:100%" }, t("Cancel & discard"));
    stop.addEventListener("click", () => { w.stop = true; cs._walk = { phase: "idle", room: w.room, polls: [] }; ctx.actions.renderRooms(); });
    card.appendChild(stop);
    return wrap;
  }

  if (w.phase === "summary" && w.summary) {
    const s = w.summary;
    card.appendChild(el("div", { style: "font-size:13px;color:#e2e8f0;font-weight:600" }, t("{room}: walk complete", { room: w.room })));
    card.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;margin-top:6px;line-height:1.5" }, summaryText(s)));
    const ho = h.heldoutLine(el, calData.heldout);
    if (ho) card.appendChild(ho);
    if (!s.enough) {
      card.appendChild(el("div", { style: "font-size:12px;color:#f59e0b;margin-top:8px" },
        t("Too little was heard to save. Check the device is on and near the receivers, then walk again.")));
    }
    if (s.previous_walk_points) {
      card.appendChild(el("div", { style: "font-size:12px;color:#f59e0b;margin-top:8px" },
        t("{room} already has a walk. Saving replaces that walk only; other calibration points stay as they are.", { room: w.room })));
    }
    const row = el("div", { style: "display:flex;gap:8px;margin-top:12px" });
    if (s.enough) {
      const save = el("button", { class: "btn save-pulse", style: "flex:1" }, t("Save this walk?"));
      save.addEventListener("click", async () => {
        const replace = !!s.previous_walk_points;
        if (replace && !confirm(t("Replace the earlier walk of {room}?", { room: w.room }))) return;
        save.disabled = true;
        save.textContent = t("Saving and re-testing…");
        try {
          const r = await ctx.actions.wsCall("padspan_ha/calibration_room_walk_save", {
            room: w.room, map_id: cs.mapId || "", device_id: cs.deviceId || "", duration_s: WALK_S,
            polls: w.polls, replace,
          });
          ctx.state.calibration = await ctx.actions.calibrationGet();
          cs._walk = { phase: "saved", room: w.room, polls: [], result: r };
          ctx.toast(t("Walk saved: {n} points for {room}.", { n: r.added, room: w.room }));
          _awaitAfter(ctx, cs._walk);
        } catch (e) {
          ctx.toast(t("Save failed: {why}", { why: ctx.helpers.errorText(e) }), true);
          save.disabled = false;
          save.textContent = t("Save this walk?");
          return;
        }
        ctx.actions.renderRooms();
      });
      row.appendChild(save);
    }
    const discard = el("button", { class: "btn inline", style: "flex:1" }, t("Discard"));
    discard.addEventListener("click", () => { cs._walk = { phase: "idle", room: w.room, polls: [] }; ctx.actions.renderRooms(); });
    row.appendChild(discard);
    card.appendChild(row);
    return wrap;
  }

  if (w.phase === "saved" && w.result) {
    const r = w.result;
    card.appendChild(el("div", { style: "font-size:13px;color:#52b788;font-weight:700" },
      t("✓ {room}: {n} points saved", { room: w.room, n: r.added }) + (r.replaced ? " " + t("(replaced {n} from the earlier walk)", { n: r.replaced }) : "")));
    const b = h.heldoutLine(el, r.heldout_before), a = h.heldoutLine(el, w.after);
    if (b) { b.textContent = t("Before: {line}", { line: b.textContent }); card.appendChild(b); }
    if (a) { a.textContent = t("After: {line}", { line: a.textContent }); card.appendChild(a); }
    else card.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-top:10px" },
      w.afterGaveUp ? t("Still working on the new score. Calibration → Model shows it once it is ready.")
        : t("Re-testing with the walk in…")));
    const chg = changeWord(r.heldout_before, w.after);
    if (chg) {
      card.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-top:6px" },
        chg === "up" ? t("Fingerprints got more rooms right.") : chg === "down"
          ? t("Fingerprints got fewer rooms right. Walk the room again, or remove the walk.") : t("About the same as before.")));
    }
    card.appendChild(el("button", { class: "btn", style: "margin-top:12px",
      onclick: () => { cs._walk = { phase: "idle", room: "", polls: [] }; ctx.actions.renderRooms(); } }, t("Walk another room")));
    return wrap;
  }

  // Idle: pick the room and start.
  card.appendChild(el("div", { class: "muted", style: "font-size:12px;line-height:1.5;margin-bottom:10px" },
    t("Carrying {device}. Pick a room, press Start and walk slowly around it for {s} seconds.", { device: cs.deviceLabel || cs.deviceId, s: WALK_S }) + " " +
      t("PadSpan listens to every receiver while you walk, then shows what it heard before anything is saved.")));
  // The carry and moved-receiver tips (calibration_results.js calTips).
  if (h.tips) card.appendChild(h.tips(el));
  if (!rooms.length) {
    card.appendChild(el("div", { style: "font-size:12px;color:#f59e0b" }, t("This floor has no rooms drawn yet. Draw them in Mapping first.")));
    return wrap;
  }
  const sel = el("select", { style: "width:100%;margin-bottom:10px" });
  sel.appendChild(el("option", { value: "" }, t("Choose a room…")));
  for (const r of rooms) {
    const o = el("option", { value: r }, walked(r) ? t("{room} (walked)", { room: r }) : r);
    if (r === w.room) o.selected = true;
    sel.appendChild(o);
  }
  sel.addEventListener("change", () => { w.room = sel.value; ctx.actions.renderRooms(); });
  card.appendChild(sel);
  const start = el("button", { class: "btn", style: "width:100%" }, t("Start walking"));
  start.disabled = !w.room;
  start.addEventListener("click", () => _start(ctx, cs, h));
  card.appendChild(start);
  if (w.room && walked(w.room)) {
    const rm = el("button", { class: "btn inline", style: "width:100%;margin-top:8px" }, t("Remove the walk of {room}", { room: w.room }));
    rm.addEventListener("click", async () => {
      if (!confirm(t("Remove the walk of {room}? Only its walk points go; other calibration points stay.", { room: w.room }))) return;
      try {
        const r = await ctx.actions.wsCall("padspan_ha/calibration_room_walk_remove", { room: w.room });
        ctx.state.calibration = await ctx.actions.calibrationGet();
        ctx.toast(t("Removed {n} walk points from {room}.", { n: r.removed, room: w.room }));
      } catch (e) { ctx.toast(t("Remove failed: {why}", { why: ctx.helpers.errorText(e) }), true); }
      ctx.actions.renderRooms();
    });
    card.appendChild(rm);
  }
  return wrap;
}

// A held-out result that covers the save: stamped with the save's seq or
// later (a run already going when the walk was saved does not count).
export function coversSave(ho, seq) {
  return !!ho && typeof ho.seq === "number" && typeof seq === "number" && ho.seq >= seq;
}

// The re-test runs in the background (heldout_rerun); look again a few
// times for a result that covers the save, never holding anything up.
function _awaitAfter(ctx, w) {
  const seq = w.result && w.result.heldout_seq;
  let tries = 0;
  const look = async () => {
    if (ctx.state._calib?._walk !== w) return;
    tries++;
    try {
      const d = await ctx.actions.calibrationGet();
      ctx.state.calibration = d;
      const ho = d && d.heldout;
      if (coversSave(ho, seq)) w.after = ho;
    } catch (_) { /**/ }
    if (!w.after && tries >= 12) w.afterGaveUp = true;
    if (!w.after && !w.afterGaveUp) setTimeout(look, 5000);
    ctx.actions.renderRooms();
  };
  setTimeout(look, 3000);
}

function _start(ctx, cs, h) {
  if (h.phase(ctx.state) !== "live") {
    ctx.toast(t("Switch to Live mode, with live data from Home Assistant, to walk a room."), true);
    return;
  }
  const w = cs._walk;
  Object.assign(w, { phase: "walking", polls: [], last: {}, ticks: 0, stop: false, summary: null });
  const endAt = Date.now() + WALK_S * 1000;
  ctx.actions.renderRooms();
  const loop = async () => {
    if (w.stop || cs._walk !== w) return;
    if (walkLeft(ctx, cs)) { w.stop = true; cs._walk = { phase: "idle", room: w.room, polls: [] }; return; }
    // A fresh build, Low-power refresh or not (#118): readings from where the phone is now.
    try { await ctx.actions.refreshSnapshot({ fresh: true }); } catch (_) { /**/ }
    if (w.stop || cs._walk !== w) return;
    w.ticks++;
    const snap = h.snap(ctx);
    const row = walkRow(h.findAds(snap, cs.deviceId).perRadio, w.last, h.accept, snap);
    if (Object.keys(row).length) w.polls.push(row);
    const left = Math.max(0, Math.ceil((endAt - Date.now()) / 1000));
    if (w._ringEl) w._ringEl.innerHTML = ringSvg(1 - left / WALK_S, String(left));
    if (w._countEl) w._countEl.textContent = t("Poll #{n} · {fresh} with fresh readings", { n: w.ticks, fresh: w.polls.length });
    if (Date.now() < endAt) { setTimeout(loop, Math.min(POLL_MS, endAt - Date.now())); return; }
    try {
      w.summary = await ctx.actions.wsCall("padspan_ha/calibration_room_walk_preview", { room: w.room, polls: w.polls });
      w.phase = "summary";
    } catch (e) {
      ctx.toast(t("Could not read the walk: {why}", { why: ctx.helpers.errorText(e) }), true);
      w.phase = "idle";
    }
    ctx.actions.renderRooms();
  };
  loop();
}
