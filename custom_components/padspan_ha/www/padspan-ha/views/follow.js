// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
// PadSpan HA – Follow view
// Real-time tag tracker: pick a tag, see its current room + floor, movement log, and alert config.
// Position updates arrive via the existing 5s live-snapshot poll — no extra timers needed.

// Locate lives here as an option (2026-09-23): it works on where the
// followed object is right now, the same live poll Follow already runs.
const { deviceName, pickName } = await import(`./device_name.js${new URL(import.meta.url).search}`);
// Its words in the panel's language (views/i18n.js; English is the key).
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`);
const PL = await import(`./placed.js${new URL(import.meta.url).search}`);
// A big crowd's strangers not heard for 15 minutes, asked for when this screen opens (views/held_objects.js).
const HELD = await import(`./held_objects.js${new URL(import.meta.url).search}`);
const locateView =
  await import(`./locate.js${new URL(import.meta.url).search}`);
// Reduce motion: the panel's one check (iso_motion.js).
const { prefersStill } = await import(`./iso_motion.js${new URL(import.meta.url).search}`);
// Whether a device is followed: the settings' list, or for a screen given none, the snapshot's own word (whos_where.js).
const { followedOf } = await import(`./whos_where.js${new URL(import.meta.url).search}`)
  .catch(() => ({ followedOf: (o, s, byList) => !!byList() }));
// Who an alert tells: the places chosen, shown and changed here (views/alert_recipients.js), as in Manage and Settings.
const REC = await import(`./alert_recipients.js${new URL(import.meta.url).search}`);

export function render(ctx) {
  const { el, esc, helpBtn, radioShortId } = ctx.helpers;
  const _sid = (source) => radioShortId ? radioShortId(source || "") : "";
  const isBasic = ctx.state.complexity === "basic";

  const snap     = (ctx.state.live && ctx.state.live.snapshot) || null;
  const dataMode = ctx.state.dataMode || "sample";

  // All tracked objects from snapshot (and a big crowd's older strangers, for the picker)
  const _objs = HELD.withHeld(ctx, snap && snap.objects, undefined, { always: true });
  const allObjects = (_objs && Array.isArray(_objs.list)) ? _objs.list : [];
  const haAreas    = (ctx.state.model && Array.isArray(ctx.state.model.areas))  ? ctx.state.model.areas  : [];
  const haFloors   = (ctx.state.model && Array.isArray(ctx.state.model.floors)) ? ctx.state.model.floors : [];
  const radios     = (snap && snap.ble && Array.isArray(snap.ble.radios)) ? snap.ble.radios : [];
  const ads        = (snap && snap.ble && Array.isArray(snap.ble.advertisements)) ? snap.ble.advertisements : [];

  // ── Persistent state ────────────────────────────────────────────────────────
  if (!ctx.state.followAddr) ctx.state.followAddr = "";

  // ?follow=<tag> in the page's link (panel.js): once the tags are in, the one
  // whose key, address or name it is becomes the followed one, for this page
  // only (nothing saved). Not found: say so once and keep what was there.
  if (ctx.state._followRequest && allObjects.length) {
    const want = String(ctx.state._followRequest), w = want.toUpperCase();
    ctx.state._followRequest = null;
    const hit = allObjects.find(o => [o.key, o.canonical_id, o.address, o.entity_id, o.padspan_id].some(v => v && String(v).toUpperCase() === w))
      || allObjects.find(o => [o.user_label, o.label, o.name].some(v => v && String(v).toUpperCase() === w));
    if (hit) ctx.state.followAddr = hit.key || hit.address || hit.entity_id || "";
    else if (ctx.toast) ctx.toast(t("No tag called \"{tag}\" to follow.", { tag: want }), true);
  }

  // ── Resolve chosen object ────────────────────────────────────────────────────
  const addr   = ctx.state.followAddr || "";
  const chosen = addr ? (allObjects.find(o => {
    const id = o.address||o.entity_id||"";
    if (id === addr || id.toUpperCase() === addr.toUpperCase()) return true;
    // Also match by key or canonical_id (ibeacon/private_ble use stable keys).
    // Case-insensitive: followed_addrs are stored uppercase while backend
    // object keys are lowercase ("ibeacon:...", "irk:...").
    const addrU = addr.toUpperCase();
    if (o.key === addr || o.canonical_id === addr) return true;
    if ((o.key && String(o.key).toUpperCase() === addrU) ||
        (o.canonical_id && String(o.canonical_id).toUpperCase() === addrU)) return true;
    // Match rotating MACs
    if (o.all_addresses && o.all_addresses.some(a => String(a).toUpperCase() === addr.toUpperCase())) return true;
    return false;
  }) || null) : null;

  // Movement log (gap #17, best-in-class roadmap: unify Follow's history
  // onto the SAME server API history.js's Movement tab and manage.js's
  // History tab already share, instead of a THIRD independent client-side
  // tracker — this one previously an in-memory ring buffer, reset on every
  // page reload, that only ever saw room labels this browser tab happened
  // to be open for. Keyed on the resolved object's own canonical `key`
  // (what presence_coordinator.py/movement_store.py actually record
  // under `device`) rather than the raw followed address, which does not
  // always match it (rotating MACs, ibeacon/private_ble keys).
  const movementKey = chosen ? chosen.key : null;
  // Fetched again every 30 s while the same tag stays selected: fetched only
  // on a new selection, the log froze at the moment the tag was picked.
  const _mvStale = Date.now() - (ctx.state._followMovementAt || 0) > 30000;
  if (movementKey && (ctx.state._followMovementKey !== movementKey || (_mvStale && !ctx.state._followMovementLoading))) {
    if (ctx.state._followMovementKey !== movementKey) ctx.state._followMovementEntries = null;
    ctx.state._followMovementKey = movementKey;
    ctx.state._followMovementAt = Date.now();
    ctx.state._followMovementLoading = true;
    ctx.actions.wsCall("padspan_ha/movement_history_get", { device: movementKey, limit: 60 }).finally(() => {
      ctx.state._followMovementLoading = false;
    }).then(r => {
      if (ctx.state._followMovementKey !== movementKey) return;   // superseded by a later selection
      // Redrawn only for something new, and only on Follow: an unchanged
      // refresh redrew the whole view outside the poll's guards (flicker,
      // and an unguarded render of whatever view was open by then).
      const next = (r && r.entries) || [];
      const changed = JSON.stringify(next) !== JSON.stringify(ctx.state._followMovementEntries);
      ctx.state._followMovementEntries = next;
      if (changed && ctx.state.view === "follow") ctx.actions.renderRooms();
    }).catch(() => {
      // A failed refresh keeps the log it had; a failed first fetch shows none.
      if (ctx.state._followMovementKey === movementKey && ctx.state._followMovementEntries == null) {
        ctx.state._followMovementEntries = [];
      }
    });
  }

  // ── Header ──────────────────────────────────────────────────────────────────
  const header = el("div", { class: "row", style: "margin-bottom:14px" }, [
    el("div", { class: "grow" }, [
      el("div", { class: "row", style: "align-items:center;gap:8px" }, [
        el("div", { class: "h1" }, t("Follow")),
        helpBtn("follow"),
      ]),
      el("div", { class: "muted" }, isBasic
        ? t("Track exactly where a person or object is right now.")
        : t("Track a tag's real-time location. Position updates every ~5 s in Live mode.")),
    ]),
    !ctx.state._dataModeKnown ? null
      : dataMode !== "live"
      ? el("span", { class: "badge warn" }, t("Sample mode — switch to Live for real data"))
      : el("span", { class: "badge" }, t("Live · auto-refresh 5 s")),
  ]);

  // ── Tag selector ─────────────────────────────────────────────────────────────
  const selectorCard = _buildSelector(ctx, el, helpBtn, allObjects, addr, isBasic);

  if (!chosen) {
    ctx.state._followLocateRefresh = null;
    return el("div", { id: "follow" }, [header, selectorCard,
      el("div", { class: "card" }, [
        isBasic
          ? el("div", { style: "font-size:16px;font-weight:700;margin-bottom:8px" }, t("Choose a tag above to start tracking it"))
          : el("div", { style: "font-weight:700" }, t("No tag selected")),
        el("div", { class: "muted", style: "margin-top:6px" }, ctx.state._followLocateOn
          ? t("Use the selector above to choose a tag — 📍 Locate will then guide you to it.")
          : t("Use the selector above to choose a tag to follow.")),
      ]),
    ]);
  }

  // ── Current status ──────────────────────────────────────────────────────────
  const statusCard = _buildStatus(ctx, el, helpBtn, chosen, haAreas, haFloors, ads, dataMode, isBasic);

  // ── Locate (option, off until picked) ───────────────────────────────────────
  const locateKey = chosen.key || chosen.address || chosen.entity_id || "";
  const locateBtn = el("button", { class: "btn inline", style: ctx.state._followLocateOn
    ? "font-weight:700;background:#818cf822;color:#818cf8;border-color:#818cf8" : "" },
    "📍 " + (ctx.state._followLocateOn ? t("Locate: on") : t("Locate")));
  locateBtn.addEventListener("click", () => {
    ctx.state._followLocateOn = !ctx.state._followLocateOn;
    ctx.actions.renderRooms();
  });
  const locateRow = el("div", { style: "margin:0 0 10px" }, [locateBtn]);
  const locateCard = ctx.state._followLocateOn && locateKey
    ? locateView.render(ctx, { targetKey: locateKey }) : null;
  // panel.js calls this on every live poll (see locate.js's _refresh).
  ctx.state._followLocateRefresh = locateCard
    ? () => { if (locateCard.isConnected) locateCard._refresh(); } : null;

  // ── Mini-map (room grid with tag highlighted) ────────────────────────────────
  const mapCard = _buildMapCard(ctx, el, helpBtn, snap, chosen, haAreas, haFloors, radios);

  // ── Movement log (advanced only) ─────────────────────────────────────────────
  const logCard = isBasic ? null : _buildLog(el, ctx.state._followMovementEntries);

  // ── Alert config ─────────────────────────────────────────────────────────────
  const alertCard = _buildAlerts(ctx, el, helpBtn, addr, chosen, haAreas, dataMode, isBasic);

  return el("div", { id: "follow" }, [header, selectorCard, statusCard, locateRow, locateCard, mapCard, logCard, alertCard].filter(Boolean));
}

// ── Tag selector card ──────────────────────────────────────────────────────────
function _buildSelector(ctx, el, helpBtn, allObjects, currentAddr, isBasic) {
  const card = el("div", { class: "card", style: "margin-bottom:10px" });

  card.appendChild(el("div", { class: "card-head" }, [
    el("div", { class: isBasic ? "h2" : "muted", style: isBasic ? "" : "font-size:12px" }, t("Choose a tag to follow")),
    helpBtn("follow_selector"),
  ]));

  // Sort: strongest RSSI first (identified objects with no RSSI sort after those with RSSI)
  const sorted = [...allObjects].sort((a, b) => {
    const ra = a.rssi ?? -999, rb = b.rssi ?? -999;
    if (ra !== rb) return rb - ra;
    if (!!a.identified !== !!b.identified) return a.identified ? -1 : 1;
    const na = deviceName(a, "");
    const nb = deviceName(b, "");
    return na.localeCompare(nb);
  });

  const _quietMode = !!(ctx.state.settings && ctx.state.settings.quiet_mode);
  const _isScanner = ctx.helpers.isScanner;

  // Build flat list of selectable items
  const items = [];
  for (const o of sorted) {
    const id = o.address || o.entity_id || "";
    if (!id) continue;
    if (_isScanner(o)) continue;
    if (_quietMode && !o.user_label && !o.identified && !followedOf(o, ctx.state.settings, () => ctx.actions.followedHas(id))) continue;
    const name = pickName(o, id);
    const room = o.room ? ` · ${o.room}` : "";
    const rssiStr = o.rssi != null ? ` (${o.rssi} dBm)` : "";
    const kind = "[" + (o.kind === "entity" ? t("Entity") : (o.identified ? t("Tagged") : t("Unidentified"))) + "]";
    items.push({ id, label: `${kind} ${name}${room}${rssiStr}`, search: `${name} ${o.room || ""} ${id}`.toLowerCase() });
  }

  // Current selection display
  const currentItem = items.find(i => i.id === currentAddr);

  // Search input
  const wrap = document.createElement("div");
  wrap.style.cssText = "position:relative";

  const input = document.createElement("input");
  input.type = "text";
  input.placeholder = currentItem ? currentItem.label : t("Search tags...");
  input.className = "select";
  input.style.cssText = "width:100%;box-sizing:border-box;cursor:text";
  input.value = "";

  // Clear button (visible when a tag is selected)
  const clearBtn = document.createElement("button");
  clearBtn.textContent = "\u00d7";
  clearBtn.style.cssText = "position:absolute;right:8px;top:50%;transform:translateY(-50%);background:none;border:none;color:#94a3b8;font-size:18px;cursor:pointer;padding:2px 6px;display:" + (currentAddr ? "block" : "none");
  clearBtn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    ctx.state.followAddr = "";
    try { localStorage.removeItem("padspan_followAddr"); } catch (e) { /* storage blocked */ }
    ctx.actions.renderRooms();
  });

  // Dropdown results list
  const list = document.createElement("div");
  list.style.cssText = "position:absolute;left:0;right:0;top:100%;max-height:280px;overflow-y:auto;background:#1b3526;border:1px solid #2d4a38;border-radius:0 0 8px 8px;z-index:100;display:none";

  const _select = (id) => {
    list.style.display = "none";
    input.value = "";
    ctx.state.followAddr = id;
    // Remembered across reloads (the panel reads it at start; nothing wrote it).
    try { localStorage.setItem("padspan_followAddr", id || ""); } catch (e) { /* storage blocked */ }
    if (id && !ctx.actions.followedHas(id)) {
      ctx.actions.followedToggle(id);
      return;
    }
    ctx.actions.renderRooms();
  };

  const _renderList = (query) => {
    list.innerHTML = "";
    const q = (query || "").toLowerCase().trim();
    const filtered = q ? items.filter(i => i.search.includes(q)) : items;
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.style.cssText = "padding:10px 12px;color:#64748b;font-size:12px";
      empty.textContent = q ? t("No matches") : t("No tags available");
      list.appendChild(empty);
      return;
    }
    for (const item of filtered.slice(0, 50)) {
      const row = document.createElement("div");
      row.style.cssText = "padding:8px 12px;font-size:13px;color:#e2e8f0;cursor:pointer;border-bottom:1px solid #1b3526";
      row.textContent = item.label;
      row.addEventListener("mouseenter", () => { row.style.background = "#1b3526"; });
      row.addEventListener("mouseleave", () => { row.style.background = ""; });
      row.addEventListener("mousedown", (ev) => { ev.preventDefault(); _select(item.id); });
      if (item.id === currentAddr) row.style.cssText += ";background:#1a3a2a;color:#52b788;font-weight:600";
      list.appendChild(row);
    }
  };

  input.addEventListener("focus", () => {
    _renderList(input.value);
    list.style.display = "block";
  });
  input.addEventListener("input", () => {
    _renderList(input.value);
    list.style.display = "block";
  });
  input.addEventListener("blur", () => {
    // Small delay so mousedown on list items fires first
    setTimeout(() => { list.style.display = "none"; }, 150);
  });

  wrap.appendChild(input);
  wrap.appendChild(clearBtn);
  wrap.appendChild(list);
  card.appendChild(wrap);
  return card;
}

// ── Current status card ────────────────────────────────────────────────────────
function _buildStatus(ctx, el, helpBtn, chosen, haAreas, haFloors, ads, dataMode, isBasic) {
  const _rsid = ctx.helpers.radioShortId || (() => "");
  const _sid = (source) => _rsid(source || "");
  const obj    = chosen;
  const userLabel = obj.user_label || "";
  const name   = deviceName(obj, t("Unknown"));
  const room   = obj.room || "—";
  const addr   = obj.address || "";
  // Resolve canonical address for tag/rename (same logic as _showObjectDetail)
  const kind = obj.kind || "";
  const tagAddr = kind === "private_ble" ? (obj.canonical_id || addr)
                : kind === "ibeacon"     ? (obj.key || obj.address || "")
                : addr;
  const canRename = (kind==="ble"||kind==="private_ble"||kind==="ibeacon") && !!tagAddr;

  // Floor from HA area
  const haArea  = haAreas.find(a => a.name === room);
  const haFloor = haFloors.find(f => f.id === (haArea?.floor_id || ""));
  const floor   = haFloor ? haFloor.name : "—";

  // Radios seeing this tag (from advertisements) — match by address, all_addresses, or _xref
  const allAddr = new Set();
  if (addr) allAddr.add(addr.toUpperCase());
  for (const a of (obj.all_addresses || [])) allAddr.add(String(a).toUpperCase());
  if (obj.label_link) allAddr.add(String(obj.label_link.address).toUpperCase());
  const seenBy = ads
    .filter(a => {
      if (!a.address) return false;
      if (allAddr.has(a.address.toUpperCase())) return true;
      const xr = a._xref;
      if (xr && xr.canonical_id && xr.canonical_id === obj.canonical_id) return true;
      return false;
    })
    .sort((a, b) => (b.rssi || -999) - (a.rssi || -999));

  const rssiClass = v => {
    if (v >= -60) return "badge";
    if (v >= -80) return "badge warn";
    return "badge err";
  };

  // Enhanced security on, for someone who is not an administrator: no adverts reach this screen
  // (ws_common.trim_if_enhanced_security), so the device's own age says when it was last heard.
  const radioNote = ctx.helpers.radioDataNote ? ctx.helpers.radioDataNote() : null;
  const lastSeen = (() => {
    if (!seenBy.length && !radioNote) return null;
    const s = seenBy.length ? seenBy[0].age_s : obj.age_s;
    if (s == null) return null;
    const v = Math.max(0, Math.round(Number(s)));
    if (v < 60) return t("{n}s ago", { n: v });
    return t("{n}m ago", { n: Math.round(v / 60) });
  })();

  const statusBadge = obj.identified
    ? el("span", { class: "badge" }, t("identified"))
    : el("span", { class: "badge warn" }, t("unidentified"));
  const how = PL.placedLine(obj);
  const knnBadge = how.text
    ? el("span", { class: "badge", style: `background:#12241b;color:${how.colour};border:1px solid #2d6a4f` }, how.text)
    : null;

  // Rename button (inline — uses same tagObjectPrompt as Details modal)
  const renameBtn = canRename ? el("button", {class:"btn inline", style:"font-size:11px;padding:2px 8px",
    onclick:()=> ctx.actions.tagObjectPrompt(tagAddr, userLabel)
  }, userLabel ? t("Rename") : t("Name this tag")) : null;

  if (isBasic) {
    // Basic mode: large room name + floor, simple last-seen
    const detailsBtnBasic = el("button", {class:"btn inline", style:"margin-left:auto",
      onclick:()=> ctx.actions.showObjectDetail(obj)
    }, t("Details →"));
    return el("div", { class: "card", style: "margin-bottom:10px" }, [
      el("div", { class: "card-head" }, [
        el("div", { class: "h2" }, name),
        renameBtn,
        knnBadge,
        helpBtn("follow_map"),
        detailsBtnBasic,
      ].filter(Boolean)),
      el("div", { style: "margin-top:8px" }, [
        el("div", { class: "muted", style: "font-size:12px" }, t("Currently in")),
        el("div", { style: "font-size:28px;font-weight:800;color:#52b788;margin-top:2px" }, room),
        floor !== "—" ? el("div", { class: "muted", style: "margin-top:4px" }, t("Floor: {floor}", { floor })) : null,
        lastSeen ? el("div", { class: "muted", style: "margin-top:8px" }, t("Last seen: {ago}", { ago: lastSeen })) : null,
        ctx.actions.labelLines ? ctx.actions.labelLines(obj, "own") : null,
      ].filter(Boolean)),
    ]);
  }

  const radiosEl = seenBy.length
    ? el("div", { style: "display:flex;flex-wrap:wrap;gap:6px;margin-top:6px" },
        seenBy.map(a => el("span", { class: rssiClass(a.rssi || -999) },
          `${_sid(a.source||"")}${_sid(a.source||"")?" ":""}${ctx.helpers.radioName(a.source||"")||(a.source||"?")} ${a.rssi != null ? a.rssi + " dBm" : ""}`
        ))
      )
    : (radioNote || el("div", { class: "muted", style: "margin-top:4px;font-size:12px" }, t("No active detections")));

  return el("div", { class: "card", style: "margin-bottom:10px" }, [
    el("div", { style: "display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:8px" }, [
      el("div", { style: "font-size:18px;font-weight:800;color:#e2e8f0" }, name),
      renameBtn,
      statusBadge,
      knnBadge,
      el("button", {class:"btn inline", style:"margin-left:auto",
        onclick:()=> ctx.actions.showObjectDetail(obj)
      }, t("Details →")),
    ].filter(Boolean)),
    el("div", { class: "grid-2" }, [
      el("div", {}, [
        el("div", { class: "muted", style: "font-size:11px" }, t("Current room")),
        el("div", { style: "font-size:20px;font-weight:700;color:#52b788;margin-top:2px" }, room),
        el("div", { class: "muted", style: "font-size:11px;margin-top:2px" }, t("Floor: {floor}", { floor })),
      ]),
      el("div", {}, [
        el("div", { class: "muted", style: "font-size:11px" }, t("Detected by")),
        radiosEl,
        lastSeen ? el("div", { class: "muted", style: "font-size:11px;margin-top:4px" }, t("Last seen: {ago}", { ago: lastSeen })) : null,
      ].filter(Boolean)),
    ]),
    addr ? el("div", { class: "muted", style: "font-size:11px;margin-top:8px" }, t("Address: {address}", { address: addr })) : null,
    ctx.actions.labelLines ? ctx.actions.labelLines(obj, "own") : null,
  ].filter(Boolean));
}

// ── Mini-map ───────────────────────────────────────────────────────────────────
function _buildMapCard(ctx, el, helpBtn, snap, chosen, haAreas, haFloors, radios) {
  const roomTagMap = ctx.state.roomTagMap || {};
  const allObjects = (snap && snap.objects && Array.isArray(snap.objects.list)) ? snap.objects.list : [];

  const chosenRoom = chosen.room || "";
  const chosenAddr = chosen.address || chosen.entity_id || "";

  // Build room list
  const roomSet = new Set(haAreas.map(a => a.name));
  for (const r of Object.keys(roomTagMap)) roomSet.add(r);
  const rooms = Array.from(roomSet).sort();

  if (!rooms.length) {
    return el("div", { class: "card", style: "margin-bottom:10px" }, [
      el("div", { class: "muted" }, t("No rooms configured. Add areas in HA Settings → Areas, labels & zones.")),
    ]);
  }

  // Radio→room mapping
  const radiosByRoom = {};
  for (const r of radios) {
    const a = r.area_name || "";
    if (a) (radiosByRoom[a] = radiosByRoom[a] || []).push(r);
  }

  const COLS = 2, BW = 380, BH = 170, GAP = 16, PX = 14, PY = 14;
  const rows = Math.ceil(rooms.length / COLS);
  const svgW = COLS * (BW + GAP) - GAP + PX * 2;
  const svgH = rows * (BH + GAP) - GAP + PY * 2;
  const PALETTE = ["#52b788","#4caf50","#43a047","#388e3c","#66bb6a","#81c784","#a5d6a7","#2e7d32"];
  const _esc = s => String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;");

  let s = `<svg viewBox="0 0 ${svgW} ${svgH}" xmlns="http://www.w3.org/2000/svg" width="100%" style="display:block;font-family:system-ui,sans-serif">`;
  s += `<rect width="${svgW}" height="${svgH}" fill="#071008" rx="8"/>`;

  rooms.forEach((room, idx) => {
    const col = idx % COLS;
    const row = Math.floor(idx / COLS);
    const x = PX + col * (BW + GAP);
    const y = PY + row * (BH + GAP);
    const isActive = room === chosenRoom;
    const color = PALETTE[idx % PALETTE.length];
    const strokeW = isActive ? "3" : "1.5";
    const fillOp = isActive ? "22" : "10";

    s += `<rect x="${x}" y="${y}" width="${BW}" height="${BH}" fill="${color}${fillOp}" stroke="${color}" stroke-width="${strokeW}" rx="10"/>`;
    // Cap the room name so a long HA area name can't overlap the neighboring box.
    const roomName = room.length > 20 ? room.substring(0, 20) + "…" : room;
    s += `<text x="${x + BW/2}" y="${y + 22}" text-anchor="middle" fill="${color}" font-size="16" font-weight="700">${_esc(roomName)}</text>`;

    const haArea  = haAreas.find(a => a.name === room);
    const haFloor = haFloors.find(f => f.id === (haArea?.floor_id || ""));
    if (haFloor) {
      s += `<text x="${x + BW/2}" y="${y + 37}" text-anchor="middle" fill="${color}88" font-size="11">${_esc(haFloor.name)}</text>`;
    }

    // Radios in this room
    const roomRadios = radiosByRoom[room] || [];
    roomRadios.slice(0, 5).forEach((r, ri) => {
      const rx = x + 22 + ri * 52, ry = y + 100;
      s += `<circle cx="${rx}" cy="${ry}" r="14" fill="none" stroke="#52b788" stroke-width="0.7" opacity="0.25"/>`;
      s += `<circle cx="${rx}" cy="${ry}" r="8"  fill="none" stroke="#52b788" stroke-width="1"   opacity="0.5"/>`;
      s += `<circle cx="${rx}" cy="${ry}" r="4"  fill="#52b788"/>`;
    });

    // Chosen tag marker — bright pulsing ring (SMIL: it grows its radius under a
    // 1.5 px line, which the compositor would thicken). Reduce motion: its first frame, held.
    if (isActive) {
      const tx = x + BW / 2, ty = y + BH / 2 + 14;
      if (prefersStill()) s += `<circle cx="${tx}" cy="${ty}" r="18" fill="none" stroke="#5eead4" stroke-width="1.5" opacity="0.4"/>`;
      else {
        s += `<circle cx="${tx}" cy="${ty}" r="24" fill="none" stroke="#5eead4" stroke-width="1.5" opacity="0.3">`;
        s += `<animate attributeName="r" values="18;30;18" dur="2s" repeatCount="indefinite"/>`;
        s += `<animate attributeName="opacity" values="0.4;0.1;0.4" dur="2s" repeatCount="indefinite"/>`;
        s += `</circle>`;
      }
      s += `<circle cx="${tx}" cy="${ty}" r="13" fill="#5eead4" opacity="0.2"/>`;
      s += `<circle cx="${tx}" cy="${ty}" r="9"  fill="#5eead4" opacity="0.95"/>`;
      s += `<circle cx="${tx}" cy="${ty}" r="4.5" fill="#071008"/>`;
      const lbl = deviceName(chosen, t("Tag")).substring(0, 14);
      s += `<text x="${tx}" y="${ty + 26}" text-anchor="middle" fill="#5eead4" font-size="11" font-weight="600">${_esc(lbl)}</text>`;
    }
  });

  s += `</svg>`;

  const wrap = document.createElement("div");
  wrap.innerHTML = s;

  return el("div", { class: "card", style: "margin-bottom:10px" }, [
    el("div", { class: "card-head" }, [
      el("div", { class: "h2" }, t("Location map")),
      helpBtn("follow_map"),
    ]),
    el("div", { class: "muted", style: "margin-bottom:10px;font-size:12px" },
      chosenRoom
        ? t("Showing: {name} is in {room}", { name: deviceName(chosen, t("Tag")), room: chosenRoom })
        : t("Tag has no room assignment yet.")),
    wrap,
  ]);
}

// ── Movement log ───────────────────────────────────────────────────────────────
function _buildLog(el, history) {
  const card = el("div", { class: "card", style: "margin-bottom:10px" });
  card.appendChild(el("div", { class: "h2" }, t("Movement log")));

  if (history === null) {
    card.appendChild(el("div", { class: "muted", style: "margin-top:6px" }, t("Loading…")));
    return card;
  }
  if (!history.length) {
    card.appendChild(el("div", { class: "muted", style: "margin-top:6px" }, t("No movement recorded yet for this tag.")));
    return card;
  }

  // Server timestamps are epoch SECONDS (movement_store.py's time.time()),
  // not the milliseconds this card's own client-side clock used to hand it.
  const fmtTs = ts => {
    try {
      const d = new Date(ts * 1000);
      return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    } catch { return ""; }
  };

  const rows = [...history].reverse().slice(0, 30);
  const table = el("table", { class: "table", style: "margin-top:8px" }, [
    el("thead", {}, el("tr", {}, [
      el("th", {}, t("Time")),
      el("th", {}, t("Room")),
      el("th", {}, ""),
    ])),
    el("tbody", {}, rows.map((entry) => {
      // A first-ever room confirmation is recorded with `from` unset (gap
      // #17, best-in-class roadmap) — the same distinction history.js's
      // Movement tab now makes, so the two views agree on what this means.
      const firstSeen = !entry.from;
      const detail = firstSeen
        ? el("td", { style: "font-size:11px;color:#a78bfa;font-weight:600" }, "✨ " + t("First seen"))
        : el("td", { class: "muted", style: "font-size:11px" }, `← ${entry.from}`);
      return el("tr", {}, [
        el("td", { class: "mono", style: "font-size:11px;color:#94a3b8" }, fmtTs(entry.ts)),
        el("td", { style: "font-weight:600;color:#5eead4" }, entry.to || "—"),
        detail,
      ]);
    })),
  ]);
  card.appendChild(table);
  return card;
}

// ── Alert configuration (per-device, inline in Follow) ────────────────────────
function _buildAlerts(ctx, el, helpBtn, addr, chosen, haAreas, dataMode, isBasic) {
  // addr → {on_room_change, on_arrive, on_depart, recipients, watch_rooms...}, as follow_alert_get answered. None read
  // yet (PadSpan's alerts still loading): no form, which would show a stored alert as a new one and save over it.
  if (!REC.alertsRead(ctx.state)) return REC.readingAlerts(el, t("Movement Alerts"), ctx.state);
  // Each field as the form reads it (REC.alertOf); a stored value that is not an alert: a new alert's form (Manage
  // deletes it).
  const cfg = REC.alertOf(ctx.state.followAlertConfig[addr]) || {};
  const name = deviceName(chosen, addr || t("tag"));
  // Active: saved with somewhere to send it and something ticked (views/alert_recipients.js; placesN: how many places,
  // also for someone who is sent only the count).
  const saved = !!((REC.placesN(cfg) || REC.waiting(cfg)) && (cfg.on_room_change || cfg.on_arrive || cfg.on_depart));

  const card = el("div", { class: "card" });
  card.appendChild(el("div", { class: "card-head" }, [
    el("div", { class: "h2" }, t("Movement Alerts")),
    saved ? el("span",{class:"badge",style:"border-color:#52b788;color:#52b788;font-size:10px;margin-left:8px"},t("Active")) : null,
    helpBtn("follow_alerts"),
  ].filter(Boolean)));

  card.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:12px" },
    t("Alerts to your phone or by email when this tag moves rooms, arrives home or leaves. Sent through Home Assistant's notify service.")
  ));

  // Whether this person may save the alert (REC.mayChange, the save's own permission): anyone else reads it, with no
  // control they can't use (no Save, the ticks shown as they are), and how many places it goes to, never which (the
  // owner's choice, 2026-12-28): so no Send Test either, which tests the places the form shows.
  const may = REC.mayChange(ctx);
  // Where it goes: the places chosen, one row each (a mail service and the address it mails, a phone); nothing is
  // picked for an alert when it is sent (presence_coordinator.py async_send_follow_alert, alert_recipients.py).
  const places = REC.recipientRows(el, { state: ctx.state, ws: (m) => ctx.actions.wsCall(m.type, {}) }, {
    rows: REC.alertRecipients(cfg), picked: cfg.picked_at_update, savedNow: cfg.saved_now === true, unused: cfg.address_not_used, unusedAs: cfg._unused_one_address, unusedBoxes: cfg._unused_mailboxes, unusedCanMail: cfg._unused_can_mail, reachedBy: cfg._unused_reached_by, mayChange: may, count: REC.placesN(cfg), waiting: REC.waiting(cfg), now: cfg._places_now,
    alarms: cfg._alarms_read === false ? [] : cfg.notice_places,   // only what the alarms read (alarms_read)
    // Remove beside that line: the server's answer is the alert as stored, and the form is drawn again from it.
    removeAlarms: may ? (stops) => ctx.actions.wsCall("padspan_ha/follow_alert_alarms_remove", { addr, ...(stops ? { stops } : {}) }) : null,
    removed: (r) => { if (REC.savedAs(ctx.state, addr, r)) ctx.actions.renderRooms(); },
    roomNever: !!cfg.on_room_change && !String(cfg.notify_service || "").trim() && !String(cfg.email || "").trim(),
    onChange: (rows) => { REC.keepRows(cfg, rows); ctx.state.followAlertConfig[addr] = cfg; },
  });

  // On-change toggle
  const chkChange = el("input", { type: "checkbox" });
  if (cfg.on_room_change) chkChange.checked = true;
  chkChange.addEventListener("change", () => {
    cfg.on_room_change = chkChange.checked;
    ctx.state.followAlertConfig[addr] = cfg;
  });

  // Arrive/depart toggles — the SAME two events the HA bus already fires
  // (padspan_device_arrived/departed) and PadSpan automation rules already
  // trigger on, now reaching the same notify path on_room_change already
  // has, not a second one (presence_coordinator.py's _run_automations,
  // _send_follow_notify shared with the room-change alert below).
  const chkArrive = el("input", { type: "checkbox" });
  if (cfg.on_arrive) chkArrive.checked = true;
  chkArrive.addEventListener("change", () => {
    cfg.on_arrive = chkArrive.checked;
    ctx.state.followAlertConfig[addr] = cfg;
  });
  const chkDepart = el("input", { type: "checkbox" });
  if (cfg.on_depart) chkDepart.checked = true;
  chkDepart.addEventListener("change", () => {
    cfg.on_depart = chkDepart.checked;
    ctx.state.followAlertConfig[addr] = cfg;
  });
  if (!may) for (const c of [chkChange, chkArrive, chkDepart]) c.disabled = true;

  const saveStatus = el("span", { class: "muted", style: "font-size:11px" });
  if (REC.justSaved(ctx.state, addr)) { saveStatus.textContent = t("Saved"); saveStatus.style.color = "#52b788"; }
  const saveBtn = el("button", { class: "btn", style: "margin-top:10px" }, t("Save"));
  saveBtn.addEventListener("click", async () => {
    if (dataMode !== "live") { saveStatus.textContent = t("Switch to Live mode first."); return; }
    saveStatus.textContent = t("Saving…"); saveStatus.style.color = "";
    try {
      // Who it tells is the rows shown: the server refuses nobody, in its own words, with a suggestion. The form
      // sends what it showed (_places_state), which decides what no rows means (alert_recipients.left_as_stored).
      const r = await ctx.actions.followAlertSave({ addr, config: { ...cfg, recipients: places.rows() } });
      saveStatus.textContent = t("Saved");
      saveStatus.style.color = "#52b788";
      if (REC.savedAs(ctx.state, addr, r)) ctx.actions.renderRooms();
    } catch (e) {
      saveStatus.textContent = ctx.helpers.errorText(e);
      saveStatus.style.color = "#f87171";
    }
  });

  const testBtn = el("button", { class: "btn", style: "margin-top:10px" }, t("Send Test"));
  testBtn.addEventListener("click", async () => {
    if (dataMode !== "live") { saveStatus.textContent = t("Switch to Live mode first."); return; }
    saveStatus.textContent = t("Sending test…"); saveStatus.style.color = "";
    testBtn.disabled = true;
    try {
      // To exactly the places shown, and to nobody else: a Test that passes is an alert that arrives there.
      const r = await ctx.actions.wsCall("padspan_ha/notify_test", { recipients: places.rows(), key: chosen.key || addr, addr,
        ...REC.shownState(cfg) });
      saveStatus.textContent = REC.testedWords(r);
      saveStatus.style.color = ((r && r.results) || []).every(x => x.sent) ? "#52b788" : "#fbbf24";
    } catch (e) {
      // Whole: cut at 60 it lost the advice ("pick where to send again").
      saveStatus.textContent = t("Test failed: {why}", { why: ctx.helpers.errorText(e) });
      saveStatus.style.color = "#f87171";
    } finally { testBtn.disabled = false; }
  });

  if (isBasic) {
    card.appendChild(el("div", { style: "display:flex;flex-direction:column;gap:12px" }, [
      el("div", {}, [
        el("div", { class: "muted", style: "font-size:11px;margin-bottom:3px" }, t("Send to")),
        places.node,
      ]),
      el("label", { style: "display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px" }, [
        chkChange, el("span", {}, t("Alert me when {name} moves", { name })),
      ]),
      el("label", { style: "display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px" }, [
        chkArrive, el("span", {}, t("Alert me when {name} arrives home", { name })),
      ]),
      el("label", { style: "display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px" }, [
        chkDepart, el("span", {}, t("Alert me when {name} leaves", { name })),
      ]),
    ]));
  } else {
    const watchRooms = cfg.watch_rooms || [];
    const roomNames = haAreas.map(a => a.name).sort();
    const checkboxes = roomNames.map(room => {
      const chk = el("input", { type: "checkbox" });
      if (watchRooms.includes(room)) chk.checked = true;
      if (!may) chk.disabled = true;
      chk.addEventListener("change", () => {
        const wr = cfg.watch_rooms || [];
        if (chk.checked) { if (!wr.includes(room)) wr.push(room); }
        else { const i = wr.indexOf(room); if (i >= 0) wr.splice(i, 1); }
        cfg.watch_rooms = wr;
        ctx.state.followAlertConfig[addr] = cfg;
      });
      return el("label", { style: "display:flex;align-items:center;gap:5px;cursor:pointer;font-size:12px" }, [chk, el("span", {}, room)]);
    });

    card.appendChild(el("div", { style: "display:flex;flex-direction:column;gap:12px" }, [
      el("div", {}, [
        el("div", { class: "muted", style: "font-size:11px;margin-bottom:3px" }, t("Send to")),
        places.node,
      ]),
      el("label", { style: "display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px" }, [
        chkChange,
        el("span", {}, t("Alert on every room change for \"{name}\"", { name })),
      ]),
      el("label", { style: "display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px" }, [
        chkArrive,
        el("span", {}, t("Alert when \"{name}\" arrives home", { name })),
      ]),
      el("label", { style: "display:flex;align-items:center;gap:8px;cursor:pointer;font-size:13px" }, [
        chkDepart,
        el("span", {}, t("Alert when \"{name}\" leaves", { name })),
      ]),
      checkboxes.length ? el("div", {}, [
        el("div", { class: "muted", style: "font-size:11px;margin-bottom:4px" }, t("Only alert for these rooms (unchecked = all):")),
        el("div", { style: "display:flex;flex-wrap:wrap;gap:8px" }, checkboxes),
      ]) : null,
    ].filter(Boolean)));
  }

  card.appendChild(el("div",{style:"display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:10px"},[may ? saveBtn : null, may ? testBtn : null, saveStatus].filter(Boolean)));
  return card;
}

