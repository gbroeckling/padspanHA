// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// "Import from a robot vacuum" (vacuum_import.py, ws_vacuum.py), beside the
// Sweet Home 3D import on the Mapping tab's Rooms card. Closed until clicked.
//
//   import   a Valetudo map file, the robot's Valetudo address, or its map
//            camera → a preview (picture, size, rooms) → "Add as a new map".
//            The commit adds a NEW map and only rooms PadSpan does not have.
//   live     after an import from a camera or address: show the robot on the
//            maps (off until ticked)
//   walker   a BLE tag riding on the robot: spots it stood still on wait in
//            a review pile; nothing goes into calibration until accepted here
//   link     onto a floor that already has a plan and rooms (2026-11-27):
//            the robot's map lined up with them, keeping them, and read
//            again to re-fit it (robovac_link.js, its own words)
//   locked   without the Robot vacuum add-on (from December 1, editions.js
//            vacuumAllowed): what brings it back, and what never needs it
//            (ws_vacuum.py refuses none of these): the link and the walker
//            turned off, the waiting points rejected, the robot unlinked, and
//            a run stopped or undone (the runs come with vacuum_status).
//
// Its state lives on ctx.state._vacuumImport so the Rooms card can redraw
// around it without losing a preview.
//
// 2026-11-29 (the owner's P10 set up through these screens): the words changed
// since then are group robot; the map camera picked stays picked, and is the
// robot's own once the robot is picked (st.cam); on a floor that has rooms,
// adding the picture alone is no longer the button that stands out, and adds
// no rooms unless ticked; and a link whose live place is off says what it is for.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`)
  .catch(() => ({ t: _fill }));

// Several robots in one house (robovac_fleet.js, group robot2; 2026-12-01): this block is for the robot last used in
// this browser (its card sets it), with the robots' tabs while there are two or more. Optional: robot 1's, as before.
const FL = await import(`./robovac_fleet.js${new URL(import.meta.url).search}`).catch(() => null);

/** ctx with its requests naming the robot last used (robot_fleet.py); robot 1's ctx as it is (its requests name
 *  none, as they always did). */
function robotCtx(ctx){
  const base = ctx._base || ctx, robot = FL ? FL.lastRobot() : "1";
  if (robot === "1") return base;
  return { ...base, _base: base, _robot: robot,
    actions: { ...base.actions, wsCall: (type, data) => base.actions.wsCall(type, FL.withRobot(robot, data)) } };
}

/** A floor's name from the model (its id while the model has none). */
const floorName = (ctx, id) => ((((ctx.state.model && ctx.state.model.floors) || []).find(f => f && f.id === id)) || {}).name || id;

function S(ctx){
  if (!ctx.state._vacuumImport) ctx.state._vacuumImport = { open: false, preview: null, status: null, pending: null, busy: false };
  return ctx.state._vacuumImport;
}

/** Whether the block still shows ctx's robot (review 2026-12-01): an answer for another robot is nobody's. */
const ours = (ctx, st) => S(ctx) === st && (st.robot || "1") === (ctx._robot || "1");

async function refresh(ctx){
  const st = S(ctx);
  try {
    const status = await ctx.actions.wsCall("padspan_ha/vacuum_status", {});
    const pending = status.pending ? (await ctx.actions.wsCall("padspan_ha/vacuum_cal_pending_list", {})).pending : [];
    if (ours(ctx, st)) { st.status = status; st.pending = pending; }
  } catch (err) {
    // The robot last used was removed meanwhile (another screen): robot 1's block instead (drawn again below, it
    // reads robot 1's).
    if (err && err.code === "unknown_robot" && ctx._robot && FL) FL.rememberRobot("1");
    else if (ours(ctx, st)) st.status = { error: String(err.message || err) };
  }
  ctx.actions.renderRooms();
}

/** The map entities it can read: every camera, and each image entity with calibration_points (Roborock Custom Map's
 *  map, rcm/image.py:478-482; Roborock's own map images have none); maps first. */
function cameras(ctx){
  const states = (ctx.hass && ctx.hass.states) || {};
  const ids = Object.keys(states).filter(e => e.startsWith("camera.")
    || (e.startsWith("image.") && "calibration_points" in ((states[e] && states[e].attributes) || {})));
  const map = (e) => e.includes("map") || e.startsWith("image.");
  return ids.sort((a, b) => (map(b) - map(a)) || a.localeCompare(b));
}

/** The waiting points, each with Reject (and Accept, when `accept`), and Reject all. */
function pendingList(ctx, box, pend, accept){
  const { el } = ctx.helpers;
  if (!pend.length) return;
  const list = el("div", { style: "display:flex;flex-direction:column;gap:3px;max-height:180px;overflow:auto;font-size:11px" });
  for (const pt of pend) {
    list.appendChild(el("div", { style: "display:flex;gap:6px;align-items:center" }, [
      el("span", {}, `${pt.x_m.toFixed(2)}, ${pt.y_m.toFixed(2)} m · ${pt.floor_id} · ${(pt.scanner_readings || []).length} scanners · ${String(pt.collected_at || "").slice(0, 16).replace("T", " ")}`),
      accept ? el("button", { class: "btn inline", onclick: async () => {
        try { await ctx.actions.wsCall("padspan_ha/vacuum_cal_pending_accept", { point_id: pt.id }); ctx.toast("Added to calibration"); }
        catch (err) { ctx.toast("Not added: " + ctx.helpers.errorText(err), true); }
        refresh(ctx);
      } }, "Accept") : null,
      el("button", { class: "btn inline", "data-vacuum": "reject", onclick: async () => {
        await ctx.actions.wsCall("padspan_ha/vacuum_cal_pending_reject", { point_id: pt.id }); refresh(ctx);
      } }, "Reject"),
    ]));
  }
  box.appendChild(el("div", { style: "font-size:12px" }, `${pend.length} candidate point${pend.length === 1 ? "" : "s"} waiting for review`));
  box.appendChild(list);
  box.appendChild(el("button", { class: "btn inline", "data-vacuum": "reject-all", style: "align-self:flex-start", onclick: async () => {
    if (!confirm(`Reject all ${pend.length} candidate points? Calibration is not touched.`)) return;
    await ctx.actions.wsCall("padspan_ha/vacuum_cal_pending_reject", { all: true }); refresh(ctx);
  } }, "Reject all"));
}

/** Without the add-on: switch off, reject, unlink, stop and undo; nothing that reads the robot or adds a point. */
function lockedPart(ctx, box, s, st){
  const { el } = ctx.helpers;
  const set = async (args) => {
    try { await ctx.actions.wsCall("padspan_ha/vacuum_link_set", args); }
    catch (err) { ctx.toast(ctx.helpers.errorText(err), true); }
    refresh(ctx);
  };
  const lk = s.link, wk = s.walker || {};
  if (lk && lk.enabled) box.appendChild(el("button", { class: "btn inline", "data-vacuum": "live-off", style: "align-self:flex-start",
    onclick: () => set({ enabled: false, walker_enabled: false }) }, "Stop showing the robovac on the maps"));
  else if (wk.enabled) box.appendChild(el("button", { class: "btn inline", "data-vacuum": "walker-off", style: "align-self:flex-start",
    onclick: () => set({ walker_enabled: false }) }, "Stop collecting calibration candidates"));
  pendingList(ctx, box, st.pending || [], false);
  const call = async (type, args, ok) => {
    try { const r = await ctx.actions.wsCall(type, args || {}); const m = ok(r); if (m) ctx.toast(m); }
    catch (err) { ctx.toast(ctx.helpers.errorText(err), true); }
    refresh(ctx);
  };
  if (s.run) box.appendChild(el("div", { style: "display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12px" }, [
    el("span", {}, `A room location run is going: spot ${s.run.spot} of ${s.run.spots}, ${s.run.added} added`),
    el("button", { class: "btn inline", "data-vacuum": "stop", onclick: () => call("padspan_ha/vacuum_run_stop", {},
      () => "Stopping: the robovac goes back to its dock") }, "Stop")]));
  // Every run whose points are still in calibration, newest first, each undoable (the robovac card's own list).
  for (const r of (s.runs || []).filter(x => x.state !== "running" && !x.undone && x.points_kept > 0)) {
    const when = String(r.started || "").slice(0, 16).replace("T", " ");
    const n = r.points_kept;
    box.appendChild(el("div", { style: "display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12px" }, [
      el("span", {}, `Run ${when} UTC, ${r.room || (r.rooms || []).join(", ") || "all rooms"}: ${n} point${n === 1 ? "" : "s"}` +
        (r.state === "interrupted" ? " (ended when PadSpan restarted)" : "")),
      el("button", { class: "btn inline", "data-vacuum": "undo", onclick: () => {
        if (!confirm(`Remove the ${n} point${n === 1 ? "" : "s"} this run added? Every other calibration point stays as it is.`)) return;
        call("padspan_ha/vacuum_run_undo", { run_id: r.id }, (res) => {
          const k = (res && res.removed) || 0;
          return `Removed ${k} point${k === 1 ? "" : "s"}`;
        });
      } }, "Undo")]));
  }
  if (lk) box.appendChild(el("button", { class: "btn inline", style: "align-self:flex-start", onclick: () => {
    if (confirm("Unlink the robovac? The imported map and rooms stay; the pending points stay too.")) set({ unlink: true, enabled: false, walker_enabled: false });
  } }, "Unlink robovac"));
}

/** The row and, once opened, its panel. floorId: the Rooms card's floor. locked: without the Robot vacuum add-on,
 *  { needs } (what brings it back, said in the row): only what switches off, rejects and undoes. */
export function vacuumImportBlock(ctx, floorId, locked = null){
  ctx = robotCtx(ctx);
  const { el } = ctx.helpers;
  const st = S(ctx);
  // The block holds one robot's data (review 2026-12-01): another robot picked since (its card's tabs, the Atlas's),
  // what it held goes, the robot picker's too, and it is read again for that one, so nothing here ever acts on a robot
  // other than the one it shows.
  if ((st.robot || "1") !== (ctx._robot || "1")) {
    // A map camera the robot's own card just handed here (robovac_works.js openImport, camRobot) is that robot's: kept.
    const cam = st.camRobot === (ctx._robot || "1") ? st.cam : null;
    Object.assign(st, { robot: ctx._robot || "1", status: null, pending: null, preview: null, previewFloor: null, cam,
      camRobot: cam ? st.camRobot : null });
    ctx.state._robotPick = null;
    if (st.open) refresh(ctx);
  }
  const wrap = el("div", { class: "vacuum-import", style: "margin-bottom:4px" });
  const row = el("div", { style: "display:flex;align-items:center;gap:8px;flex-wrap:wrap" });
  row.appendChild(el("button", { class: "btn inline" + (st.open ? " primary" : ""),
    onclick: () => { st.open = !st.open; if (st.open && !st.status) refresh(ctx); else ctx.actions.renderRooms(); } },
    locked ? "🤖 Robovac" : "🤖 Import from a robovac"));
  row.appendChild(locked
    ? el("span", { class: "muted", "data-vacuum": "addon", style: "font-size:11px" },
      `${locked.needs || ""} You can still turn its link off, reject its waiting points, and stop or undo a run.`.trim())
    : el("span", { class: "muted", style: "font-size:11px" },
      t("Valetudo, or a robovac in Home Assistant: line its map up with this floor (your rooms stay), or add it as a new floor plan.")));
  wrap.appendChild(row);
  if (!st.open) return wrap;

  const box = el("div", { style: "border:1px solid rgba(255,255,255,0.12);border-radius:8px;padding:8px;margin-top:6px;display:flex;flex-direction:column;gap:6px" });
  // Two robots or more (the status's "fleet"): their tabs; everything below is the picked robot's.
  const fleet = st.status && st.status.fleet;
  const tabs = FL ? FL.tabsRow((tag, style, text) => el(tag, { style: style || "" }, text === undefined ? [] : text),
    { row: "display:flex;gap:6px;flex-wrap:wrap", btn: "", primary: "" }, fleet, ctx._robot || "1", (id) => {
      FL.rememberRobot(id);
      Object.assign(st, { status: null, pending: null, preview: null, previewFloor: null });
      refresh(robotCtx(ctx));
    }) : null;
  if (tabs) {
    for (const b of Array.from(tabs.children)) b.className = "btn inline" + (b.getAttribute("aria-selected") === "true" ? " primary" : "");
    box.appendChild(tabs);
  }
  if (locked) {
    const s = st.status;
    if (s && s.error) box.appendChild(el("span", { class: "muted", style: "font-size:11px" }, s.error));
    else if (s) lockedPart(ctx, box, s, st);
    wrap.appendChild(box);
    return wrap;
  }
  // Sent here by the robot's card to re-fit its map (panel.js ?robot=refit): the link is read first.
  if (st.refit && !st.status && !st.reading) { st.reading = true; refresh(ctx).then(() => { st.reading = false; }); }
  const run = async (args) => {
    st.busy = true; ctx.actions.renderRooms();
    // Always for a floor (the Rooms card's, or the link's for a re-fit): one with rooms answers with a fit.
    const fl = args.floor_id || floorId;
    try {
      const got = await ctx.actions.wsCall("padspan_ha/vacuum_import_preview", { ...args, floor_id: fl });
      if (ours(ctx, st)) { st.preview = got; st.previewFloor = fl; }
    } catch (err) {
      if (ours(ctx, st)) st.preview = null;
      ctx.toast("Robovac map: " + ctx.helpers.errorText(err), true);
    }
    st.busy = false; ctx.actions.renderRooms();
  };

  // ── where the map comes from ──
  const src = el("div", { style: "display:flex;gap:6px;flex-wrap:wrap;align-items:center" });
  const file = document.createElement("input");
  file.type = "file"; file.accept = ".json,application/json"; file.style.display = "none";
  file.addEventListener("change", async () => {
    const f = file.files && file.files[0];
    file.value = "";
    if (f) run({ json_text: await f.text() });
  });
  src.appendChild(file);
  src.appendChild(el("button", { class: "btn inline", onclick: () => file.click() }, "Map file (.json)"));
  const url = el("input", { type: "text", placeholder: "Valetudo address, e.g. http://valetudo.local", style: "min-width:220px;font-size:12px" });
  src.appendChild(url);
  src.appendChild(el("button", { class: "btn inline", onclick: () => url.value.trim() && run({ url: url.value.trim() }) }, "Read"));
  // The camera picked stays picked while the block is drawn again; the robot's own map camera once it is picked
  // (robovac_works.js pickPart, or its card's import link).
  const cams = cameras(ctx), picked = st.cam && cams.includes(st.cam) ? st.cam : "";
  const cam = el("select", { style: "font-size:12px;max-width:240px", onchange: (e) => { st.cam = e.currentTarget.value; st.camRobot = ctx._robot || "1"; } });
  cam.appendChild(el("option", { value: "" }, "…or its map camera"));
  for (const id of cams) cam.appendChild(el("option", { value: id, selected: id === picked ? "" : null }, id));
  if (picked) cam.value = picked;
  src.appendChild(cam);
  src.appendChild(el("button", { class: "btn inline", onclick: () => cam.value && run({ entity_id: cam.value }) }, "Read camera"));
  box.appendChild(src);
  if (st.busy) box.appendChild(el("span", { class: "muted", style: "font-size:11px" }, "Reading…"));

  // ── the preview ──
  const p = st.preview;
  if (p) {
    const pv = el("div", { style: "display:flex;gap:10px;flex-wrap:wrap;align-items:flex-start" });
    pv.appendChild(el("img", { src: "data:image/png;base64," + p.png_base64, alt: "Robovac map",
      style: "max-width:260px;max-height:200px;border-radius:4px;background:#fff" }));
    const info = el("div", { style: "display:flex;flex-direction:column;gap:4px;font-size:12px" });
    info.appendChild(el("div", {}, `${p.scale_x_m.toFixed(1)} × ${p.scale_y_m.toFixed(1)} m · ${p.rooms.length} room${p.rooms.length === 1 ? "" : "s"}${p.dock ? " · dock found" : ""}`));
    if (p.rooms.length) info.appendChild(el("div", { class: "muted" }, p.rooms.map(r => r.name).join(", ")));
    if (p.warnings.length) info.appendChild(el("div", { class: "muted", style: "font-size:11px" }, "Notes: " + p.warnings.join(" · ")));
    const name = el("input", { type: "text", value: "Robovac map", style: "font-size:12px" });
    // A floor that already has rooms: the robot is linked below; the picture alone, unlinked, adds no rooms unless ticked.
    const drawn = !!(p.floor && p.floor.empty === false);
    const rooms = el("input", { type: "checkbox" }); rooms.checked = !drawn;
    info.appendChild(name);
    info.appendChild(el("label", { style: "font-size:11px" }, [rooms, " Add its rooms (any room PadSpan already has is skipped)"]));
    info.appendChild(el("button", { class: "btn inline" + (drawn ? "" : " primary"), "data-vacuum": "add-map", onclick: async (e) => {
      e.currentTarget.disabled = true;
      try {
        const r = await ctx.actions.wsCall("padspan_ha/vacuum_import_commit",
          { floor_id: floorId, name: name.value.trim() || "Robovac map", include_rooms: rooms.checked });
        ctx.toast(`✔ Robovac map added — ${r.rooms_added.length} room(s) added` +
          (r.rooms_skipped.length ? `, ${r.rooms_skipped.length} already there (kept)` : ""));
        st.preview = null;
        await ctx.actions.mapsRefresh();
        await ctx.actions.modelRefresh();
        await refresh(ctx);
      } catch (err) { ctx.toast("Import failed: " + ctx.helpers.errorText(err), true); ctx.actions.renderRooms(); }
    } }, drawn ? t("Add the picture only, without linking the robovac, on {floor}", { floor: floorName(ctx, floorId) })
      : t("Add as a new map on {floor}", { floor: floorName(ctx, floorId) })));
    info.appendChild(el("span", { class: "muted", style: "font-size:11px" },
      "It is placed at the house's origin — line it up with your other plans in Mapping → Line up floors if you have them."));
    pv.appendChild(info);
    box.appendChild(pv);
    // A floor that already has rooms: the robot's map lined up with them, to link it keeping them (robovac_link.js
    // fitPart, loaded only here). The button above stays, for the picture alone.
    if (p.floor && p.floor.empty === false) {
      const fit = el("div", { style: "display:flex;flex-direction:column;gap:6px;border-top:1px solid rgba(255,255,255,0.08);padding-top:6px" });
      box.appendChild(fit);
      const linked = async () => { st.preview = null; await ctx.actions.mapsRefresh(); await ctx.actions.modelRefresh(); await refresh(ctx); };
      import(`./robovac_link.js${new URL(import.meta.url).search}`)
        .then(L => L.fitPart(ctx, fit, p, st.previewFloor || floorId, linked, () => name.value.trim()))
        .catch(err => console.warn("PadSpan: robovac_link failed to load", err));
    }
  }

  // ── the link and the walker ──
  const s = st.status;
  const lk = s && s.link;
  if (lk) {
    const set = async (args) => {
      try { const got = await ctx.actions.wsCall("padspan_ha/vacuum_link_set", args); if (ours(ctx, st)) st.status = got; }
      catch (err) { ctx.toast(ctx.helpers.errorText(err), true); }
      refresh(ctx);
    };
    // A map that is only a picture (an image entity, Roborock Custom Map's) never says where the robot is.
    if (String(lk.ref || "").startsWith("image.")) box.appendChild(el("span", { class: "muted", "data-vacuum": "no-live", style: "font-size:11px" },
      t("Its map picture doesn't say where the robovac is, so it can't be shown live on the maps.")));
    else {
      const live = el("input", { type: "checkbox", onchange: (e) => set({ enabled: e.currentTarget.checked }) });
      live.checked = !!lk.enabled;
      box.appendChild(el("label", { style: "font-size:12px" }, [live, " Show the robovac live on the maps (read every 10 s from ",
        el("code", {}, lk.ref || "?"), ")"]));
      // Off after a link: what it is for, so the step after the link is not missed.
      if (!lk.enabled) box.appendChild(el("span", { class: "muted", "data-vacuum": "live-hint", style: "font-size:11px;color:#fbbf24" },
        t("Tick this to see the robovac on the Atlas. The Beacon improvement program on its card needs it too.")));
    }
    if (s.live) box.appendChild(el("span", { class: "muted", style: "font-size:11px" },
      `Robovac now at ${s.live.x_m.toFixed(1)}, ${s.live.y_m.toFixed(1)} m on ${s.live.floor_id}`));
    // How its map was lined up, and reading it again to re-fit it (robovac_link.js refitPart).
    const refit = el("div", { style: "display:flex;flex-direction:column;gap:4px" });
    box.appendChild(refit);
    import(`./robovac_link.js${new URL(import.meta.url).search}`)
      .then(L => L.refitPart(ctx, refit, lk, run))
      .catch(err => console.warn("PadSpan: robovac_link failed to load", err));
    const wk = s.walker || {};
    const tag = el("input", { type: "text", placeholder: "Tag address on the robovac (AA:BB:…)", value: wk.tag || "", style: "font-size:12px;min-width:200px" });
    const walk = el("input", { type: "checkbox", onchange: (e) => set({ walker_enabled: e.currentTarget.checked, walker_tag: tag.value.trim() }) });
    walk.checked = !!wk.enabled;
    walk.disabled = !lk.enabled;
    box.appendChild(el("div", { style: "display:flex;gap:6px;align-items:center;flex-wrap:wrap;font-size:12px" },
      [el("label", {}, [walk, " Collect calibration candidates from a tag riding on the robovac"]), tag]));
    box.appendChild(el("span", { class: "muted", style: "font-size:11px" },
      "Where the robovac stands still, the tag's readings wait here. Nothing goes into calibration until you accept it."));
    pendingList(ctx, box, st.pending || [], true);
    box.appendChild(el("button", { class: "btn inline", style: "align-self:flex-start", onclick: () => {
      if (confirm("Unlink the robovac? The imported map and rooms stay; the pending points stay too.")) set({ unlink: true, enabled: false, walker_enabled: false });
    } }, "Unlink robovac"));
  } else if (s && s.error) {
    box.appendChild(el("span", { class: "muted", style: "font-size:11px" }, s.error));
  }
  // Your robot vacuum: the robot picked from Home Assistant, and its card (robovac_works.js pickPart, loaded only
  // here, with its own words). It reads nothing until asked.
  const pick = el("div", { style: "display:flex;flex-direction:column;gap:4px;border-top:1px solid rgba(255,255,255,0.08);padding-top:6px" });
  box.appendChild(pick);
  import(`./robovac_works.js${new URL(import.meta.url).search}`)
    .then(W => W.pickPart(ctx, pick))
    .catch(err => console.warn("PadSpan: robovac_works failed to load", err));
  wrap.appendChild(box);
  return wrap;
}
