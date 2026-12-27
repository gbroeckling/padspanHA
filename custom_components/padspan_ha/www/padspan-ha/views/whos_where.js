// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// "Who's where now": what a house without a floor plan sees first on the
// Overview. Each room a Bluetooth scanner covers (the scanner's Home
// Assistant area) and who is in it right now — the room the engine already
// gives every device without a map, from the scanner that hears it best
// (presence_coordinator.py, the nearest-scanner path). Before this, a new
// install saw a grid of boxes with six-letter labels, or the demo house,
// and the first room only after a floor plan, a scale and traced rooms.
//
// Phones Home Assistant can already tell apart (Private BLE Device) have a
// Track button: one click names and follows one, as "Track this phone" does
// for an Android phone (overview.js). A scanner with no area is named, since
// it can never give a room, and (2026-11-21) its room can be picked right here
// (views/receiver_room.js: its Home Assistant area, guessed from its name).
//
// The card keeps itself current: its own updater (data-padspan-poll, the
// card's _padspanPoll), which the panel's poll calls (panel.js
// _overviewPolled), so it never goes stale the way the static room grid did.

const { deviceName } = await import(`./device_name.js${new URL(import.meta.url).search}`);
// Its words in the panel's language (views/i18n.js; English is the key).
const { t, tn } = await import(`./i18n.js${new URL(import.meta.url).search}`);
// A receiver's room, picked where this card says it has none.
const RR = await import(`./receiver_room.js${new URL(import.meta.url).search}`).catch(() => null);
// A failed read of PadSpan's names: not read yet, or failing, and when to read again (ui_error.js, the one rule). If
// that file fails to load for this page, the card still draws: the read is then taken as not read yet (no Track, read
// again soon), as panel.js takes it until the module lands, never as a refusal guessed.
const UE = await import(`./ui_error.js${new URL(import.meta.url).search}`).catch(() => null);
const refusedRead = (e) => (UE ? UE.refusedRead(e) : { failed: null, againMs: 5000 });
const okRoom = (r) => typeof r === "string" && r !== "" && r !== "unknown" && r !== "not_home";
const up = (a) => String(a || "").toUpperCase();

/** The Bluetooth scanners in a snapshot: [{source, name, area, display_name, device_id}], area "" when
 *  the scanner's Home Assistant device has none. */
export function scannersOf(snap){
  const radios = snap && snap.ble && Array.isArray(snap.ble.radios) ? snap.ble.radios : [];
  return radios.filter(r => r && r.source).map(r => ({
    source: String(r.source),
    name: String(r.name || r.source),
    area: okRoom(r.area_name) ? r.area_name : "",
    display_name: String(r.display_name || ""),
    device_id: String(r.device_id || ""),
  }));
}

/** What these scanners give the house, as {tone, text}. The thresholds are
 *  the engine's: rooms come from the scanner that hears a device best, one
 *  room per scanner area; positions between scanners need three placed on a
 *  measured floor plan (presence_coordinator.py, need_3_pos_scanners). */
export function scannerLine(scanners){
  const n = scanners.length;
  const areas = new Set(scanners.map(s => s.area).filter(Boolean)).size;
  if (!n) return { tone: "none", text: t("No Bluetooth receivers found yet. Add an ESPHome Bluetooth proxy (or use your Home Assistant machine's own Bluetooth) and it shows up here within a minute.") };
  if (!areas) return { tone: "warn", text: tn(n, "Your receiver has no Home Assistant area yet, so PadSpan can tell home from away but not rooms. Give each receiver the area it's in.",
    "None of your {n} receivers has a Home Assistant area yet, so PadSpan can tell home from away but not rooms. Give each receiver the area it's in.") };
  if (areas === 1) return { tone: "ok", text: tn(n, "Your receiver covers one room, so you get home or away. Put one in each room you want told apart.",
    "Your {n} receivers cover one room, so you get home or away. Put one in each room you want told apart.") };
  return { tone: "ok", text: t("Your {n} receivers cover {areas} rooms. Each device goes to the room whose receiver hears it best. With three or more placed on a floor plan, PadSpan can also place devices between them, even in rooms with no receiver of their own.", { n, areas }) };
}

/** Rooms and who is in them, for a snapshot's objects:
 *  [{room, people:[{name, key, track}], others}], scanner rooms first.
 *  people: labelled, identified or followed devices (what the map shows,
 *  map_text.js overviewEntries), plus Private BLE Device phones not tracked
 *  yet (track: true). others: every other device heard in that room.
 *  A person or phone heard with no room (only by a scanner with no area)
 *  goes in a last row, room "" — never dropped, or it could be tracked
 *  nowhere. opts.followed(o), opts.away(o), opts.isScanner(o) are the
 *  panel's own. */
export function whoIsWhere(snap, scanners, opts = {}){
  const objs = snap && snap.objects && Array.isArray(snap.objects.list) ? snap.objects.list : [];
  const rooms = new Map();
  const roomOf = (r) => { if (!rooms.has(r)) rooms.set(r, { room: r, people: [], others: 0 }); return rooms.get(r); };
  for (const s of scanners || []) if (s.area) roomOf(s.area);
  // A radio object stands for the HA entity of the same address (Bermuda's,
  // a device tracker's): count the device once, as overviewEntries does.
  const radioAddrs = new Set();
  for (const o of objs) {
    if (o && ["ble", "private_ble", "ibeacon"].includes(o.kind)) {
      if (o.address) radioAddrs.add(up(o.address));
      if (Array.isArray(o.all_addresses)) for (const a of o.all_addresses) radioAddrs.add(up(a));
    }
  }
  const noRoom = { room: "", people: [], others: 0 };
  for (const o of objs) {
    if (!o || o._stale || o._ghost) continue;
    if (opts.isScanner && opts.isScanner(o)) continue;
    if (opts.away && opts.away(o)) continue;
    if (o.kind === "entity" && o.address && radioAddrs.has(up(o.address))) continue;
    const key = o.canonical_id || o.key || o.address || "";
    const known = !!(o.user_label || o.identified || (opts.followed && opts.followed(o)));
    const phone = !known && o.kind === "private_ble" && o.private_ble_name;
    const r = okRoom(o.room) ? roomOf(o.room) : (known || phone) ? noRoom : null;
    if (!r) continue;
    if (known) r.people.push({ name: String(deviceName(o, t("a device"))), key, track: false });
    else if (phone) r.people.push({ name: String(o.private_ble_name), key, track: true });
    else r.others += 1;
  }
  const scannerRooms = new Set((scanners || []).map(s => s.area).filter(Boolean));
  const list = [...rooms.values()];
  for (const r of list.concat(noRoom)) r.people.sort((a, b) => a.name.localeCompare(b.name));
  list.sort((a, b) => (scannerRooms.has(b.room) - scannerRooms.has(a.room)) || a.room.localeCompare(b.room));
  return noRoom.people.length ? list.concat(noRoom) : list;
}

/** The panel's own test for "followed" (overview.js): any of an object's
 *  addresses — a plain tag is followed by its bare address, not its key. */
export function followedObj(o, followedHas){
  return [o && o.address, o && o.entity_id, o && o.key, o && o.canonical_id].some(k => k && followedHas(k));
}

/** Whether an object is followed, as each screen shows it: by the panel's own followed list (`byList()`, each
 *  screen's own test of it: Follow changes that list at once), and, while the settings carry no list, by the
 *  snapshot's own word too (o.followed: snapshot_builder.mark_followed_and_carried). That one needs no key, so a
 *  screen without the phones' keys still knows (a phone's key is an administrator's alone). With a list in the
 *  settings the flag is not asked: it is a poll behind an Unfollow. */
export function followedOf(o, settings, byList){
  if (byList()) return true;
  return !(settings && Array.isArray(settings.followed_addrs)) && !!(o && o.followed === true);
}

const othersText = (n) => tn(n, "{n} other Bluetooth device", "{n} other Bluetooth devices");

/** Whether PadSpan's names have been read (object_label_list answered: `labels` is its answer) and none of them is
 *  this key's. Only then is a phone offered a Track: until they are read, any phone may be one the owner named, and
 *  Track would write Home Assistant's name over the owner's. */
export function unnamed(labels, key){
  return !!labels && typeof labels === "object" && !Object.keys(labels).some(k => up(k) === up(key));
}

/** Phones in Private BLE Device that no one tracks yet and that aren't heard
 *  right now (the snapshot only holds phones in range): [{name, key}]. None
 *  while PadSpan's names are not read (labels null: unnamed). */
export function phonesNotHeard(devices, labels, heardKeys, followed){
  if (!labels || typeof labels !== "object") return [];
  const lab = new Set(Object.keys(labels).map(up));
  const heard = new Set([...(heardKeys || [])].map(up));
  return (devices || [])
    .filter(d => d && d.canonical_id && d.source === "private_ble_device")
    .filter(d => !lab.has(up(d.canonical_id)) && !heard.has(up(d.canonical_id)) && !(followed && followed(d.canonical_id)))
    .map(d => ({ name: String(d.name || t("Phone")), key: d.canonical_id }))
    .sort((a, b) => a.name.localeCompare(b.name));
}

/** The card. Returns null when there is nothing for it to do (Sample mode,
 *  no snapshot yet): the caller shows it only before any room is drawn. */
export function whosWhereCard(ctx){
  const { el } = ctx.helpers;
  const snap = ctx.state.live?.snapshot;
  if (ctx.state.dataMode !== "live" || !snap) return null;
  const opts = {
    followed: (o) => followedOf(o, ctx.state.settings, () => followedObj(o, ctx.actions.followedHas)),
    away: (o) => ctx.helpers.isAway(o, ctx.helpers.awayTimeoutS(ctx.state.settings)),
    isScanner: ctx.helpers.isScanner,
  };

  const card = el("div", { class: "card", style: "border-color:#2d6a4f;margin-bottom:10px", "data-whos-where": "1" });
  card.appendChild(el("div", { style: "display:flex;align-items:baseline;gap:10px;flex-wrap:wrap" }, [
    el("div", { class: "h2", style: "margin:0" }, t("Who's where now")),
    el("span", { class: "muted", style: "font-size:12px" }, t("From your Bluetooth receivers and the Home Assistant area each one is in. No floor plan needed.")),
    ctx.helpers.helpBtn ? ctx.helpers.helpBtn("whos_where") : null,
  ].filter(Boolean)));
  const lineEl = el("div", { style: "font-size:12px;margin:8px 0" });
  const pickEl = el("div", {});   // a room for each receiver with none (views/receiver_room.js)
  const roomsEl = el("div", { style: "display:grid;gap:6px" });
  const awayEl = el("div", { style: "margin-top:8px" });
  card.appendChild(lineEl);
  card.appendChild(pickEl);
  card.appendChild(roomsEl);
  card.appendChild(awayEl);

  // With Enhanced security on, naming a device is an administrator's
  // (ws_objects.py): someone else sees the phones, without a Track that
  // would only be refused.
  const canTrack = !(ctx.state.settings?.enhanced_security === true && ctx.hass?.user?.is_admin === false);
  const track = async (btn, p) => {
    btn.disabled = true;
    btn.textContent = t("Tracking…");
    try {
      await ctx.actions.wsCall("padspan_ha/object_label_set", { address: p.key, label: p.name });
      // Before the toggle: it redraws at once, and the new card must re-read (keeping these names until it has).
      ctx.state._whosWherePhones = { ...(ctx.state._whosWherePhones || {}), again: true };
      if (!ctx.actions.followedHas(p.key)) ctx.actions.followedToggle(p.key);
      ctx.toast(t("Tracking {name}: it now has its own room and home/away sensors in Home Assistant.", { name: p.name }));
    } catch (e) {
      btn.disabled = false;
      btn.textContent = t("Track");
      ctx.toast(t("Couldn't track {name}: {why}", { name: p.name, why: ctx.helpers.errorText(e) }), true);
    }
  };
  const trackBtn = (p) => {
    if (!canTrack) return null;
    const b = el("button", { class: "btn inline", style: "font-size:11px;padding:2px 10px;margin-left:4px", title: t("Name it in PadSpan and follow it: room and home/away sensors in Home Assistant") }, t("Track"));
    b.addEventListener("click", () => track(b, p));
    return b;
  };

  // A room to pick for each receiver with none: drawn again only when which receivers have none (or the areas to pick
  // from) changed, or once one is set (it then says so), never under the pointer for someone moving rooms.
  let shownPicks = null;
  const drawPicks = (noArea, again = false) => {
    const k = JSON.stringify([noArea.map(x => x.source), RR ? RR.areaNames(ctx.state) : []]);
    if (k === shownPicks && !again) return;
    shownPicks = k;
    const picks = RR && noArea.length ? RR.roomPickers(ctx, noArea, () => { if (card.isConnected !== false) drawPicks(noArea, true); }) : null;
    pickEl.replaceChildren(...(picks ? [picks] : []));
  };

  // Redrawn only when what it shows changed: a button rebuilt under the
  // pointer on every poll can lose the click that was landing on it.
  let shown = "";
  const draw = () => {
    const s = ctx.state.live?.snapshot || snap;
    const scanners = scannersOf(s);
    const rows = whoIsWhere(s, scanners, opts);
    // Heard = listed above: a phone the snapshot still holds but shows as
    // away or stale is "not heard right now", not nowhere.
    const heard = rows.flatMap(r => r.people.map(x => x.key)).filter(Boolean);
    const phones = ctx.state._whosWherePhones || {};
    const notHeard = phonesNotHeard(phones.devices, phones.labels, heard, (k) => ctx.actions.followedHas(k));
    // A heard phone with no name in the snapshot is offered a Track only once PadSpan's names are read and none is its.
    const offer = (p) => p.track && unnamed(phones.labels, p.key);
    const reading = phones.labels ? "" : phones.failed ? "failed" : "reading";
    // The counts of other devices change on most polls: they're updated in
    // place, so the rows (and their Track buttons) are rebuilt only when
    // who is where changed.
    const key = JSON.stringify([scanners, rows.map(r => [r.room, r.people.map(p => [p, offer(p)]), r.others > 0]), notHeard,
      reading, phones.failed?.why || ""]);
    if (key === shown) {
      const spans = [...roomsEl.querySelectorAll("[data-others]")];
      for (const r of rows) {
        const span = spans.find(x => x.getAttribute("data-others") === r.room);
        if (span) span.textContent = othersText(r.others);
      }
      return;
    }
    shown = key;
    const line = scannerLine(scanners);
    lineEl.textContent = line.text;
    lineEl.style.color = line.tone === "ok" ? "#cbd5e1" : "#fbbf24";
    const noArea = scanners.filter(x => !x.area);
    if (noArea.length && noArea.length < scanners.length) {
      lineEl.textContent += " " + tn(noArea.length, "One receiver has no Home Assistant area yet, so it gives no room: {names}.",
        "{n} receivers have no Home Assistant area yet, so they give no room: {names}.", { names: noArea.map(x => x.name).join(", ") });
    }
    drawPicks(noArea);
    roomsEl.replaceChildren();
    for (const r of rows) {
      const row = el("div", { style: "display:flex;align-items:baseline;gap:10px;padding:6px 10px;border-radius:6px;background:#071008;flex-wrap:wrap" });
      row.appendChild(el("span", { style: `font-weight:700;min-width:7em;color:${r.room ? "#e2e8f0" : "#fbbf24"}` }, r.room || t("Heard, no room yet")));
      const who = el("span", { style: "flex:1;min-width:0;font-size:13px;color:#cbd5e1" });
      if (!r.people.length && !r.others) who.appendChild(el("span", { class: "muted" }, t("empty")));
      r.people.forEach((p, i) => {
        if (i) who.appendChild(document.createTextNode(" · "));
        who.appendChild(el("span", { style: p.track ? "color:#5eead4" : "font-weight:600;color:#d8f3dc" }, p.name));
        const tb = offer(p) ? trackBtn(p) : null;
        if (tb) who.appendChild(tb);
      });
      if (r.others) {
        if (r.people.length) who.appendChild(document.createTextNode(" · "));
        who.appendChild(el("span", { class: "muted", style: "font-size:12px", "data-others": r.room }, othersText(r.others)));
      }
      row.appendChild(who);
      roomsEl.appendChild(row);
    }
    // Phones Home Assistant knows but doesn't hear right now.
    awayEl.replaceChildren();
    // PadSpan's names not read yet (a start) or failing: no Track, and why (ui_error.js refusedRead); a load that
    // failed at this start says what to do in the server's words, and promises no try again.
    if (reading && canTrack) {
      awayEl.appendChild(el("div", { class: "muted", "data-names-reading": reading, style: "font-size:12px;margin-bottom:4px" },
        reading === "reading" ? t("Reading your device names. Track shows here once PadSpan has loaded them.")
          : t("Your device names could not be read: {why}", { why: phones.failed.why })
            + (phones.failed.restart ? "" : " " + t("PadSpan tries again every minute."))));
    }
    if (!canTrack && (notHeard.length || rows.some(r => r.people.some(x => x.track)))) {
      awayEl.appendChild(el("div", { class: "muted", style: "font-size:12px;margin-bottom:4px" },
        t("Enhanced security is on: an administrator can track these phones.")));
    }
    if (notHeard.length) {
      const line2 = el("div", { style: "font-size:12px;color:#94a3b8" }, t("Not heard right now:") + " ");
      notHeard.forEach((p, i) => {
        if (i) line2.appendChild(document.createTextNode(" · "));
        line2.appendChild(el("span", { style: "color:#5eead4" }, p.name));
        const tb = trackBtn(p);
        if (tb) line2.appendChild(tb);
      });
      awayEl.appendChild(line2);
    }
  };

  // Private BLE Device phones and PadSpan's labels: once, then on each redraw
  // after a Track (the snapshot alone has only the phones in range). The names
  // are kept only as object_label_list answered them (labels: null until then);
  // a failed read is not read yet or failing, and read again by itself, as
  // ui_error.js refusedRead says (the rule the alerts' read keeps): one timer at
  // a time, always of the delay of the state it reads again in, and an answer
  // it had is kept.
  const readPhones = () => {
    const was = ctx.state._whosWherePhones || {};
    ctx.state._whosWherePhones = { devices: was.devices || [], labels: was.labels || null, failed: was.failed || null,
      reading: true };
    Promise.all([
      ctx.actions.wsCall("padspan_ha/private_ble_status", {}).catch(() => ({})),
      ctx.actions.wsCall("padspan_ha/object_label_list", {}).then(r => ({ r }), e => ({ e: e || {} })),
    ]).then(([st, lb]) => {
      const now = ctx.state._whosWherePhones || {};
      const next = { devices: st?.devices || now.devices || [], labels: now.labels, failed: null };
      if (lb.r && lb.r.labels && typeof lb.r.labels === "object") next.labels = lb.r.labels;
      else if (!now.labels) {
        const { failed, againMs } = refusedRead(lb.e || {});
        next.failed = failed;
        const pending = ctx.state._whosWhereAgain;
        if (pending && pending.ms !== againMs) { clearTimeout(pending.id); ctx.state._whosWhereAgain = null; }
        if (!ctx.state._whosWhereAgain) {
          ctx.state._whosWhereAgain = { ms: againMs, id: setTimeout(() => {
            ctx.state._whosWhereAgain = null;
            if (ctx.state._whosWherePhones?.labels) return;
            ctx.state._whosWherePhones = { ...(ctx.state._whosWherePhones || {}), again: true };
            if (card.isConnected !== false) { readPhones(); draw(); }
          }, againMs) };
        }
      }
      ctx.state._whosWherePhones = next;
      // A read asked for while this one was on its way (Track, as it answered: again set over reading) is made now,
      // keeping these names until it answers: this answer may be from before the Track.
      if (now.again) readPhones();
      if (card.isConnected !== false) draw();
    });
  };
  const phonesNow = ctx.state._whosWherePhones;
  if (!phonesNow || (phonesNow.again && !phonesNow.reading)) readPhones();

  const foot = el("div", { style: "display:flex;gap:8px;flex-wrap:wrap;margin-top:10px" });
  const mapBtn = el("button", { class: "btn inline", style: "font-size:12px", title: t("Upload a floor plan (or a photo of one) and trace your rooms") }, t("Make it a map"));
  // The guided Setup (views/setup.js): plan, scale, rooms, floors (two indoor
  // floors or more), receivers, phone, calibration, in order (setup_status.js
  // SETUP_STEPS), each opening its own tool.
  mapBtn.addEventListener("click", () => ctx.actions.showView("setup"));
  const demoBtn = el("button", { class: "btn inline", style: "font-size:12px", title: t("A sample house with every feature set up. Your own house is one click away.") }, t("Preview a finished house"));
  demoBtn.addEventListener("click", () => ctx.actions.setDataMode("sample"));
  foot.appendChild(mapBtn);
  foot.appendChild(demoBtn);
  card.appendChild(foot);

  draw();
  // Only isConnected === false is detached: the views' shared convention.
  card._padspanPoll = () => { if (card.isConnected !== false) draw(); };
  card.setAttribute("data-padspan-poll", "");
  return card;
}
