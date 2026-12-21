// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html

// Calibration → Radio verifier (calibration.js loads this file on first use). Every radio of a floor on its plan,
// where PadSpan has it. Tap one, hold the phone picked in Beacon and floor within 12 inches of it and press Start: for
// VERIFY_S seconds each receiver's fresh readings of the phone are kept (the capture helpers Pin & Listen uses). The
// radio tapped must hear the phone loudest of all. Then the reading is saved as a calibration point at the radio's own
// place and height, which every placement method learns from: the signal map gets readings on a floor where it had
// none (2026-12-21: 2,144 readings on Main, 4 on Upper, 0 in the Basement, and a phone in an Upper closet placed in the
// Garage below it). A radio not heard from for SILENT_S, or deaf to a phone 12 inches away, can be disabled
// (radio_disabled_set, Overview's "Disabled"). Verified is read from the points themselves (verifiedSources): nothing
// else is stored.
const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));
const { metresToMapFrac, mapFracToMetres } = await import(`./stack_transform.js${new URL(import.meta.url).search}`)
  .catch(() => ({ metresToMapFrac: () => null, mapFracToMetres: () => null }));

export const VERIFY_S = 15;      // long enough for the phone's own placement to settle while it is held still
export const SILENT_S = 600;     // Health's "not heard from in over 10 minutes"
export const NEAR_M = 0.5;       // a point this near a radio's place, on its floor, is a check of that radio
export const DEAD_ON_M = 1.0;    // the phone placed this near the radio, on its floor: double verified
export const NUDGE_M = 0.1;      // one press of a nudge arrow; a bigger move is Mapping's receiver placement

/** (x, y) moved NUDGE_M the way an arrow points on the plan as drawn (dir: "left" | "right" | "up" | "down"), its
 *  turn and lean taken into account. toF / toM: stack_transform's metresToMapFrac / mapFracToMetres. Null without a
 *  placement. */
export function nudged(tf, x, y, dir, toF, toM) {
  const f = toF(tf, x, y), d = 1e-3;
  if (!f) return null;
  const [dx, dy] = { left: [-d, 0], right: [d, 0], up: [0, -d], down: [0, d] }[dir] || [0, 0];
  const a = toM(tf, f[0], f[1]), b = toM(tf, f[0] + dx, f[1] + dy);
  if (!a || !b) return null;
  const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
  if (!(len > 0)) return null;
  return [x + ((b[0] - a[0]) / len) * NUDGE_M, y + ((b[1] - a[1]) / len) * NUDGE_M];
}
const POLL_MS = 1000;
const TAP_R = 6;                 // plan units (the plan is 100 wide): a tap this near a dot picks it

const _mean = (s) => s.reduce((a, b) => a + b, 0) / s.length;
const _has = (o, k) => !!o && Object.prototype.hasOwnProperty.call(o, k);

/** The radios PadSpan has placed on floorId: [{source, x_m, y_m, z_m, name, room, heard_s, disabled}], by name.
 *  radios: the live snapshot's (name, room, last heard); a disabled radio may be missing from it. */
export function floorRadios(positions, radios, disabled, floorId) {
  const live = new Map((radios || []).map(r => [r.source, r]));
  return Object.entries(positions || {})
    .filter(([, p]) => p && p.floor_id === floorId && typeof p.x_m === "number" && typeof p.y_m === "number")
    .map(([source, p]) => {
      const r = live.get(source) || {};
      return {
        source, x_m: p.x_m, y_m: p.y_m, z_m: typeof p.z_m === "number" ? p.z_m : null,
        name: r.display_name || r.name || source, room: r.area_name || "",
        heard_s: typeof r.last_heard_s === "number" ? r.last_heard_s : null, disabled: _has(disabled, source),
      };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** The room of the house's outlines (model room_geometry_m) that holds (x, y) on floorId, or "". A check is filed
 *  under it: the radio's Home Assistant area can name a room of another floor. */
export function roomAt(geometry, floorId, x, y) {
  for (const [room, g] of Object.entries(geometry || {})) {
    if (!g || g.floor_id !== floorId) continue;
    if (g.type === "circle") {
      if (Math.hypot(x - g.cx_m, y - g.cy_m) <= g.r_m) return room;
      continue;
    }
    const pts = Array.isArray(g.points_m) ? g.points_m : [];
    let inside = false;
    for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
      const [xi, yi] = pts[i], [xj, yj] = pts[j];
      if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
    }
    if (inside) return room;
  }
  return "";
}

/** Not heard from for SILENT_S, or not at all. */
export function silent(r) {
  return r.heard_s == null || r.heard_s > SILENT_S;
}

/** How far the phone's placement was from where the check was taken: metres, Infinity on another floor, null with
 *  none. */
export function placedOff(point, placed) {
  if (!placed || typeof placed.x_m !== "number" || typeof placed.y_m !== "number") return null;
  if (placed.floor_id !== point.floor_id) return Infinity;
  return Math.hypot(placed.x_m - point.x_m, placed.y_m - point.y_m);
}

/** Each radio's newest check: {source: {at, double, placed, off_m}}. A point checks a radio when that radio is its
 *  loudest receiver and is placed within NEAR_M of it on its floor; a radio moved on the plan since is unverified
 *  again (its check was of the old place). Double: the Radio verifier's own check, with the phone's beacon placed
 *  within DEAD_ON_M of the radio on its floor. */
export function radioChecks(points, positions) {
  const out = {};
  for (const p of points || []) {
    const rd = (p.scanner_readings || []).filter(r => typeof r.mean_rssi === "number");
    if (!rd.length || typeof p.x_m !== "number" || typeof p.y_m !== "number") continue;
    const loud = rd.reduce((a, b) => (b.mean_rssi > a.mean_rssi ? b : a));
    const at = (positions || {})[loud.source];
    if (!at || at.floor_id !== p.floor_id || Math.hypot(at.x_m - p.x_m, at.y_m - p.y_m) > NEAR_M) continue;
    const rc = p.radio_check && p.radio_check.source === loud.source ? p.radio_check : null;
    const off = rc ? placedOff(p, rc.placed) : null;
    const was = out[loud.source], when = String(p.collected_at || "");
    if (was && was.at > when) continue;
    out[loud.source] = { at: when, placed: rc ? rc.placed : null, off_m: off, double: off != null && off <= DEAD_ON_M };
  }
  return out;
}

/** What VERIFY_S seconds beside `source` showed. readings: {src: {samples: [dBm]}}.
 *  {kind: "verified" (it heard the phone loudest) | "louder" (another did) | "deaf" (it heard nothing),
 *   db: its mean, other / other_db: the loudest other radio, margin: db - other_db}. */
export function verdict(source, readings) {
  const means = Object.entries(readings || {})
    .filter(([, r]) => r && Array.isArray(r.samples) && r.samples.length)
    .map(([s, r]) => [s, _mean(r.samples)])
    .sort((a, b) => b[1] - a[1]);
  const mine = means.find(([s]) => s === source);
  if (!mine) return { kind: "deaf" };
  const other = means.find(([s]) => s !== source) || null;
  return {
    kind: means[0][0] === source ? "verified" : "louder",
    db: mine[1], other: other ? other[0] : null, other_db: other ? other[1] : null,
    margin: other ? mine[1] - other[1] : null,
  };
}

const RED = "#dc2626";
// Disabled radios flash red, unless the device asks for less motion.
const _still = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
const _flash = () => (_still() ? "" : `<animate attributeName="opacity" values="1;0.15;1" dur="1s" repeatCount="indefinite"/>`);

/** The status word and colour of a radio on the plan and in the list. */
function _status(r, done) {
  if (r.disabled) return [t("Disabled"), RED];
  if (done[r.source]?.double) return [t("Double verified"), "#22d3ee"];
  if (done[r.source]) return [t("Verified"), "#52b788"];
  if (silent(r)) return [r.heard_s == null ? t("Never heard from") : t("Not heard from for {min} min", { min: Math.round(r.heard_s / 60) }), "#f59e0b"];
  return [t("Unverified"), "#e2e8f0"];
}

const _db = (v) => String(Math.round(v));

export function renderVerifier(ctx, el, cs, calData, h) {
  const wrap = el("div", { style: "display:flex;flex-direction:column;gap:14px" });
  const v = cs._rv || (cs._rv = { pick: null, phase: "idle", result: null, mapId: null, run: 0 });

  if (!cs.deviceId) {
    wrap.appendChild(el("div", { class: "card", style: "border-color:#f59e0b" }, [
      el("div", { style: "font-size:13px;color:#f59e0b;font-weight:700" }, t("Setup required")),
      el("div", { class: "muted", style: "font-size:12px;margin-top:4px" },
        t("Pick the phone or tag you will carry, and the floor, in the Beacon and floor tab first.")),
      el("button", { class: "btn", style: "margin-top:10px", onclick: () => { cs.tab = "setup"; ctx.actions.renderRooms(); } },
        t("Go to Beacon and floor")),
    ]));
    return wrap;
  }
  const tfs = ctx.state.model?.map_transforms || {};
  const maps = (ctx.state.maps?.list || []).filter(m => tfs[m.id] && m.image?.filename && m.floor_id);
  if (!maps.length) {
    wrap.appendChild(el("div", { class: "card", style: "border-color:#f59e0b" }, t("This floor needs a measurement first")));
    return wrap;
  }
  if (!maps.some(m => m.id === v.mapId)) v.mapId = maps.some(m => m.id === cs.mapId) ? cs.mapId : maps[0].id;
  const mapData = maps.find(m => m.id === v.mapId);
  const tf = tfs[mapData.id];
  const positions = ctx.state.model?.scanner_positions_m || {};
  const list = floorRadios(positions, ctx.state.live?.snapshot?.ble?.radios, ctx.state.settings?.disabled_radios, mapData.floor_id);
  const done = radioChecks(calData.points, positions);
  const pick = list.find(r => r.source === v.pick) || null;
  const choose = (source) => {
    if (v.phase === "listening") return;
    if (v.nudge && v.nudge.source !== source) v.nudge = null;     // an unsaved nudge of another radio is let go
    v.pick = source;
    v.result = null;
    ctx.actions.renderRooms();
  };

  const card = el("div", { class: "card" });
  wrap.appendChild(card);
  card.appendChild(el("div", { class: "h2" }, t("Radio verifier")));
  card.appendChild(el("div", { style: "font-size:12px;color:#94a3b8;line-height:1.5;margin-bottom:8px" },
    t("Tap a radio on the plan or in the list. Hold the phone as close to it as you can, press Start and keep the phone still there for {s} seconds.", { s: VERIFY_S })));
  if (maps.length > 1) {
    const row = el("div", { style: "display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px" });
    for (const m of maps) {
      row.appendChild(el("button", {
        class: "tab" + (m.id === v.mapId ? " active" : ""),
        onclick: () => { if (v.phase === "listening") return; v.mapId = m.id; v.pick = null; v.result = null; v.nudge = null; ctx.actions.renderRooms(); },
      }, m.name || m.id));
    }
    card.appendChild(row);
  }

  // The plan, with a dot for each radio where PadSpan has it.
  const vbH = ((mapData.image.height || 600) / (mapData.image.width || 800)) * 100;
  const dots = [];
  for (const r of list) {
    // A radio being nudged is drawn where the nudge has it, beside a ring where it was.
    const at = v.nudge && v.nudge.source === r.source ? v.nudge : r;
    const f = metresToMapFrac(tf, at.x_m, at.y_m);
    if (!f || !(f[0] >= -0.05 && f[0] <= 1.05 && f[1] >= -0.05 && f[1] <= 1.05)) continue;
    const g = at !== r ? metresToMapFrac(tf, r.x_m, r.y_m) : null;
    dots.push({ r, x: f[0] * 100, y: f[1] * vbH, was: g ? [g[0] * 100, g[1] * vbH] : null });
  }
  const esc = ctx.helpers.esc;
  const svg = dots.map(({ r, x, y, was }) => {
    const [word, colour] = _status(r, done);
    const ghost = was ? `<circle cx="${was[0]}" cy="${was[1]}" r="3" fill="none" stroke="#94a3b8" stroke-width="0.6" stroke-dasharray="1 1"/>` : "";
    const ring = ghost + (r.source === v.pick ? `<circle cx="${x}" cy="${y}" r="5.5" fill="none" stroke="#38bdf8" stroke-width="1.2"/>` : "");
    return `${ring}<circle cx="${x}" cy="${y}" r="3" fill="${colour}" stroke="#0b1410" stroke-width="0.8"><title>${esc(r.name)} · ${esc(word)}</title>${r.disabled ? _flash() : ""}</circle>`;
  }).join("");
  const plan = el("div", { style: `position:relative;border-radius:10px;overflow:hidden;border:2px solid #1b3526;aspect-ratio:100 / ${vbH}` });
  plan.innerHTML = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 ${vbH}" preserveAspectRatio="none" style="width:100%;display:block;cursor:pointer">` +
    `<image href="${ctx.helpers.mapImageUrl(mapData)}" x="0" y="0" width="100" height="${vbH}" preserveAspectRatio="none"/>${svg}</svg>`;
  const svgEl = plan.querySelector("svg");
  if (svgEl) {
    const onTap = (ev) => {
      const box = svgEl.getBoundingClientRect();
      const touch = (ev.changedTouches && ev.changedTouches[0]) || ev;
      const x = ((touch.clientX - box.left) / box.width) * 100, y = ((touch.clientY - box.top) / box.height) * vbH;
      let best = null, bd = TAP_R;
      for (const d of dots) {
        const dd = Math.hypot(d.x - x, d.y - y);
        if (dd <= bd) { best = d; bd = dd; }
      }
      if (best) choose(best.r.source);
    };
    svgEl.addEventListener("click", onTap);
    svgEl.addEventListener("touchend", (ev) => { ev.preventDefault(); onTap(ev); });
  }
  card.appendChild(plan);
  card.appendChild(el("div", { style: "font-size:11px;color:#78909c;text-align:center;margin-top:6px" },
    list.length ? tn(list.length, "{done} of 1 radio on this floor verified", "{done} of {n} radios on this floor verified",
      { done: list.filter(r => done[r.source]).length }) : t("No radio is placed on this floor.")));

  // The list: every radio of the floor, also the ones whose dot is off the plan.
  const rows = el("div", { style: "display:flex;flex-direction:column;gap:4px;margin-top:8px" });
  for (const r of list) {
    const [word, colour] = _status(r, done);
    const state = el("span", { style: `color:${colour};white-space:nowrap;display:flex;align-items:center;gap:6px` });
    const dot = el("span", {});
    dot.innerHTML = `<svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true"><circle cx="5" cy="5" r="4" fill="${colour}">${r.disabled ? _flash() : ""}</circle></svg>`;
    state.appendChild(dot);
    state.appendChild(el("span", {}, word));
    rows.appendChild(el("button", {
      class: "btn inline",
      style: `display:flex;justify-content:space-between;gap:8px;text-align:left;${r.source === v.pick ? "border-color:#38bdf8" : r.disabled ? `border-color:${RED}` : ""}`,
      onclick: () => choose(r.source),
    }, [
      el("span", {}, r.room && r.room !== r.name ? `${r.name} · ${r.room}` : r.name),
      state,
    ]));
  }
  card.appendChild(rows);

  if (pick) wrap.appendChild(_pickCard(ctx, el, cs, v, pick, mapData, tf, done, h));
  return wrap;
}

function _pickCard(ctx, el, cs, v, r, mapData, tf, done, h) {
  const card = el("div", { class: "card" });
  const [word, colour] = _status(r, done);
  card.appendChild(el("div", { style: "display:flex;justify-content:space-between;gap:8px;font-weight:700;font-size:14px" }, [
    el("span", {}, r.room && r.room !== r.name ? `${r.name} · ${r.room}` : r.name),
    el("span", { style: `color:${colour}` }, word),
  ]));
  const line = (text, colour2) => el("div", { style: `font-size:12px;line-height:1.5;margin-top:6px;color:${colour2 || "#94a3b8"}` }, text);
  const btn = (text, onclick, primary) => el("button", { class: "btn" + (primary ? "" : " inline"), style: "flex:1", onclick }, text);
  const buttons = el("div", { style: "display:flex;gap:8px;margin-top:10px;flex-wrap:wrap" });

  if (v.phase === "listening") {
    v._countEl = line("…", "#e2e8f0");
    v._loudEl = line("");
    card.appendChild(v._countEl);
    card.appendChild(v._loudEl);
    buttons.appendChild(btn(t("Cancel & discard"), () => { v.run++; v.phase = "idle"; v.result = null; ctx.actions.renderRooms(); }));
    card.appendChild(buttons);
    return card;
  }
  if (r.disabled) {
    card.style.borderColor = RED;
    card.appendChild(line(t("{name} is disabled: nothing is placed with it.", { name: r.name }), RED));
    buttons.appendChild(btn(t("Re-enable this radio"), () => _setDisabled(ctx, r, false), true));
    card.appendChild(buttons);
    return card;
  }
  const res = v.result && v.result.source === r.source ? v.result : null;
  if (res && res.kind === "verified") {
    card.appendChild(line(res.other
      ? t("{name} heard your phone loudest: {db} dB, {margin} dB above {other}.", { name: r.name, db: _db(res.db), margin: _db(res.margin), other: _name(ctx, res.other) })
      : t("{name} heard your phone loudest: {db} dB. No other radio heard it.", { name: r.name, db: _db(res.db) }), "#52b788"));
    card.appendChild(_placedLine(ctx, line, res.placed, res.off_m));
    if (res.saved) card.appendChild(line(t("Saved as a calibration point at this radio.")));
  } else if (res && res.kind === "louder") {
    card.appendChild(line(t("{other} heard your phone louder ({other_db} dB) than {name} ({db} dB).",
      { other: _name(ctx, res.other), other_db: _db(res.other_db), name: r.name, db: _db(res.db) }), "#f59e0b"));
    card.appendChild(line(t("Is the phone right next to {name}, and is its dot on the plan where the radio really is?", { name: r.name })));
  } else if (res && res.kind === "deaf") {
    card.appendChild(line(t("{name} did not hear your phone at all.", { name: r.name }), "#f59e0b"));
  } else if (silent(r)) {
    card.appendChild(line(word, "#f59e0b"));
  } else {
    if (done[r.source]?.placed) card.appendChild(_placedLine(ctx, line, done[r.source].placed, done[r.source].off_m));
    card.appendChild(line(t("Hold your phone as close to {name} as you can, press Start, and keep it still there for {s} seconds.", { name: r.name, s: VERIFY_S })));
    card.appendChild(line(t("First check that its dot on the plan is where the radio really is: the check is saved at the dot.")));
  }
  if (v.nudge && v.nudge.source === r.source) {
    card.appendChild(_nudgeBox(ctx, el, v, r, mapData, tf, line, btn));
    return card;
  }
  buttons.appendChild(btn(res ? t("Check again") : t("Start ({s} s)", { s: VERIFY_S }), () => _listen(ctx, cs, v, r, mapData, tf, h), true));
  if ((res && res.kind === "deaf") || (!res && silent(r))) buttons.appendChild(btn(t("Disable this radio"), () => _setDisabled(ctx, r, true)));
  // Once it is verified, its dot can be nudged where it looks off (or the radio was moved a little).
  if ((res && res.kind === "verified") || done[r.source]) {
    buttons.appendChild(btn(t("Nudge its position"), () => {
      v.nudge = { source: r.source, x_m: r.x_m, y_m: r.y_m };
      ctx.actions.renderRooms();
    }));
  }
  card.appendChild(buttons);
  return card;
}

// The nudge: arrows that move the dot NUDGE_M at a time the way they point on the plan, Save through Mapping's own
// command (fabric_scanner_position_set, as Edit → Radios saves), and Mapping's placement for a bigger move.
function _nudgeBox(ctx, el, v, r, mapData, tf, line, btn) {
  const box = el("div", { style: "margin-top:10px" });
  const moved = Math.hypot(v.nudge.x_m - r.x_m, v.nudge.y_m - r.y_m);
  box.appendChild(line(t("Moved {m} m from where it was. Each arrow moves it 10 cm on the plan.", { m: moved.toFixed(1) })));
  const pad = el("div", { style: "display:grid;grid-template-columns:repeat(3,44px);gap:6px;justify-content:center;margin:10px 0" });
  const arrow = (dir, glyph, label) => el("button", {
    class: "btn inline", style: "height:44px;font-size:18px", "aria-label": label,
    onclick: () => {
      const n = nudged(tf, v.nudge.x_m, v.nudge.y_m, dir, metresToMapFrac, mapFracToMetres);
      if (n) { v.nudge.x_m = n[0]; v.nudge.y_m = n[1]; }
      ctx.actions.renderRooms();
    },
  }, glyph);
  const gap = () => el("span", {});
  for (const k of [gap(), arrow("up", "↑", t("Move up")), gap(),
                   arrow("left", "←", t("Move left")), gap(), arrow("right", "→", t("Move right")),
                   gap(), arrow("down", "↓", t("Move down")), gap()]) pad.appendChild(k);
  box.appendChild(pad);
  const row = el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" });
  const save = btn(t("Save position"), async () => {
    save.disabled = true;
    try {
      await ctx.actions.wsCall("padspan_ha/fabric_scanner_position_set", {
        source: r.source, x_m: v.nudge.x_m, y_m: v.nudge.y_m, z_m: r.z_m != null ? r.z_m : 2.4, floor_id: mapData.floor_id,
      });
      const spm = (ctx.state.model.scanner_positions_m = { ...(ctx.state.model.scanner_positions_m || {}) });
      spm[r.source] = { ...(spm[r.source] || {}), x_m: v.nudge.x_m, y_m: v.nudge.y_m, floor_id: mapData.floor_id };
      if (ctx.actions.modelRefresh) await Promise.resolve(ctx.actions.modelRefresh()).catch(() => {});
      ctx.toast(moved > NEAR_M
        ? t("Position saved. It moved more than 50 cm, so check it again at its new spot.")
        : t("Position saved."));
      v.nudge = null;
    } catch (e) {
      save.disabled = false;
      ctx.toast(t("Could not save the position: {why}", { why: ctx.helpers.errorText(e) }), true);
    }
    ctx.actions.renderRooms();
  }, true);
  row.appendChild(save);
  row.appendChild(btn(t("Cancel"), () => { v.nudge = null; ctx.actions.renderRooms(); }));
  box.appendChild(row);
  // A bigger move: Mapping's own placement, opened on this receiver (views/receivers.js openPlacement).
  box.appendChild(el("button", {
    class: "btn inline", style: "margin-top:8px;width:100%",
    onclick: async () => {
      try {
        const RX = await import(`./receivers.js${new URL(import.meta.url).search}`);
        const row2 = RX.receiverRows(ctx.state).find(x => x.source === r.source) || { name: r.name, floorId: mapData.floor_id, placed: null };
        v.nudge = null;
        RX.openPlacement(ctx, row2);
      } catch (e) {
        ctx.toast(t("Could not open receiver placement: {why}", { why: ctx.helpers.errorText(e) }), true);
      }
    },
  }, t("Bigger move? Open receiver placement")));
  return box;
}

// Where the phone's own beacon was placed at the end of a check, beside the radio.
function _placedLine(ctx, line, placed, off) {
  if (off == null) return line(t("Your phone was not placed while it was held there."), "#f59e0b");
  const floor = (ctx.state.model?.floors || []).find(f => f.id === placed.floor_id)?.name || placed.floor_id || "";
  if (off === Infinity) return line(t("Your phone was placed on {floor}: another floor.", { floor }), "#f59e0b");
  const where = { room: placed.room || floor, m: off.toFixed(1) };
  return off <= DEAD_ON_M
    ? line(t("Double verified: your phone was placed in {room}, {m} m from this radio.", where), "#22d3ee")
    : line(t("Your phone was placed in {room}, {m} m from this radio.", where), "#f59e0b");
}

// The phone's own placement in the snapshot now: {x_m, y_m, floor_id, room, by}, or null.
function _placedNow(snap, deviceId) {
  const id = String(deviceId || ""), up = id.toUpperCase();
  const o = (snap?.objects?.list || []).find(x => (x.key || "") === id || (x.canonical_id || "") === id
    || (x.entity_id || "") === id || (x.address || "").toUpperCase() === up);
  if (!o || typeof o.x_m !== "number" || typeof o.y_m !== "number" || !o.floor_id) return null;
  return { x_m: o.x_m, y_m: o.y_m, floor_id: o.floor_id, room: o.room || "", by: o.placed_by || "" };
}

function _name(ctx, source) {
  const r = (ctx.state.live?.snapshot?.ble?.radios || []).find(x => x.source === source);
  return (r && (r.display_name || r.name)) || source;
}

async function _setDisabled(ctx, r, on) {
  try {
    await ctx.actions.radioDisabledSet(r.source, on);
    // As radio_disabled_set wrote it, until the settings are next read.
    const s = ctx.state.settings || (ctx.state.settings = {});
    const d = { ...(s.disabled_radios || {}) };
    if (on) d[r.source] = { marked_at: new Date().toISOString() };
    else delete d[r.source];
    s.disabled_radios = d;
  } catch (e) {
    ctx.toast(t("Could not change the radio: {why}", { why: ctx.helpers.errorText(e) }), true);
  }
  ctx.actions.renderRooms();
}

function _listen(ctx, cs, v, r, mapData, tf, h) {
  if (h.phase(ctx.state) !== "live") {
    ctx.toast(t("Waiting for live data from Home Assistant — try again in a moment."), true);
    return;
  }
  const run = ++v.run;
  const readings = {}, last = {}, end = Date.now() + VERIFY_S * 1000;
  let placed = null;           // the phone's own placement, its newest during the check
  v.phase = "listening";
  v.result = null;
  ctx.actions.renderRooms();
  const gone = () => v.run !== run || ctx.state.view !== "calibration" || cs.tab !== "radios";
  const loop = async () => {
    if (gone()) {
      if (v.run === run) { v.phase = "idle"; v.run++; }
      return;
    }
    try { await ctx.actions.refreshSnapshot(); } catch (_) { /* the next poll tries again */ }
    if (gone()) return;
    const snap = h.snap(ctx);
    const { perRadio } = h.findAds(snap, cs.deviceId);
    for (const [src, info] of Object.entries(perRadio)) {
      if (h.accept(last, src, info)) (readings[src] || (readings[src] = { samples: [] })).samples.push(info.rssi);
    }
    placed = _placedNow(snap, cs.deviceId) || placed;
    const left = Math.max(0, Math.ceil((end - Date.now()) / 1000));
    if (v._countEl) v._countEl.textContent = t("Keep the phone still: {s} s left", { s: left });
    if (v._loudEl) {
      const best = Object.entries(readings).map(([s, x]) => [s, _mean(x.samples)]).sort((a, b) => b[1] - a[1])[0];
      v._loudEl.textContent = best ? t("Loudest so far: {name} ({db} dB)", { name: _name(ctx, best[0]), db: _db(best[1]) }) : "";
    }
    if (Date.now() < end) {
      setTimeout(loop, Math.min(POLL_MS, end - Date.now()));
      return;
    }
    v.phase = "idle";
    v.result = { ...verdict(r.source, readings), source: r.source, placed,
                 off_m: placedOff({ x_m: r.x_m, y_m: r.y_m, floor_id: mapData.floor_id }, placed) };
    if (v.result.kind === "verified") v.result.saved = await _save(ctx, cs, r, mapData, tf, readings, placed);
    if (v.run === run) ctx.actions.renderRooms();
  };
  loop();
}

// The check as a calibration point at the radio's own place and height.
async function _save(ctx, cs, r, mapData, tf, readings, placed) {
  const f = metresToMapFrac(tf, r.x_m, r.y_m) || [0.5, 0.5];
  const clamp = (x) => Math.max(0, Math.min(1, x));
  try {
    await ctx.actions.calibrationSavePoint({
      map_id: mapData.id, x_frac: clamp(f[0]), y_frac: clamp(f[1]), x_m: r.x_m, y_m: r.y_m,
      floor_id: mapData.floor_id, room: roomAt(ctx.state.model?.room_geometry_m, mapData.floor_id, r.x_m, r.y_m),
      label: `Radio check · ${r.name}`, device_id: cs.deviceId || "",
      duration_s: VERIFY_S,
      ...(r.z_m != null ? { device_height_m: r.z_m } : {}),
      radio_check: { source: r.source, placed },
      scanner_readings: Object.entries(readings).map(([source, x]) => ({ source, name: _name(ctx, source), rssi_samples: x.samples })),
    });
    ctx.state.calibration = await ctx.actions.calibrationGet();
    return true;
  } catch (e) {
    ctx.toast(t("Could not save the check: {why}", { why: ctx.helpers.errorText(e) }), true);
    return false;
  }
}
