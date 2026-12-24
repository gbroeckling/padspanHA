// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// "What the robot found" on the robovac card (the owner, 2026-11-29: "Use this
// new data to find problems and make recommendations on what the system thinks
// are errors in the mapping data or radio placement/operation", and "Can the
// robovac also check where doors and non wall sections between rooms are. Ask
// if corrections are required to doors and open spaces with multiple rooms").
// Choices about the robot go on its card: this is a section of it, drawn after
// the Beacon improvement program's block. Its words are group robot.
//
//   foundPart(kit, s, st)   the section, or null: only while the Beacon
//                           improvement program is on (off for every house
//                           until an administrator turns it on; nothing is
//                           read before), and never on a wall (the card
//                           returns before it)
//
// Each finding from padspan_ha/vacuum_findings (vacuum_findings.found) says
// what was found in plain words, how sure, and offers Show me (the right page),
// Ignore, and a door question's answers. Nothing changes unasked; an answer
// that changed the map is listed below with its Undo (padspan_ha/vacuum_found_act).
// A receiver that seems placed wrongly and points the robot contradicts are the
// Cleanup card's own list (one check, both cards): Open Cleanup changes them
// there, and Ignore here is its "It's placed right" and "Keep it".
// The findings are read when the section is first drawn, then again only when
// the Beacon program's rev changes, at most once a minute, and after each act.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
// The page's stamp: a copy reached through a 3D view's heal asks for the panel's files without its &retry=n,
// and again under its own address only if the page's failed (lights_map.js _laQ).
const _shared = new URL(import.meta.url).search.replace(/[?&]retry=\d+/, "");
const { t, tn } = await import(`./i18n.js${_shared}`)
  .catch(() => import(`./i18n.js${new URL(import.meta.url).search}`))
  .catch(() => ({ t: _fill, tn: (n, one, other, v) => _fill(n === 1 ? one : other, { n, ...v }) }));

// The receivers' words are the Cleanup card's (one check, both cards: cleanup.one_check).
const CU = await import(`./cleanup_card.js${_shared}`)
  .catch(() => import(`./cleanup_card.js${new URL(import.meta.url).search}`)).catch(() => null);

export const READ_EVERY_MS = 60000;

/** Where Show me goes for a finding (panel.js deep links). */
export function showLink(f){
  if (f.group === "placement" || f.group === "operation") return `/padspan-ha?view=maps&tab=edit&receiver=${encodeURIComponent(String(f.source || ""))}`;
  if (f.group === "calibration") return "/padspan-ha?view=calibration";
  return "/padspan-ha?view=maps&tab=edit";
}

const SURE = { high: () => t("How sure: high"), medium: () => t("How sure: medium"), low: () => t("How sure: low") };
const name = (f) => f.name && f.name !== f.source ? `${f.name} (${f.source})` : String(f.source || "");
const ids = (f) => (f.points || []).slice(0, 6).join(", ") + ((f.points || []).length > 6 ? " …" : "");
const pair = (f) => ({ a: (f.rooms || [])[0] || "", b: (f.rooms || [])[1] || "" });

/** The finding's title and words (each kind's own). */
export function words(f){
  const e = f.evidence || {};
  switch (f.kind) {
    case "changed": return [name(f), CU ? CU.receiverWords(f) : ""];
    case "moved": return [name(f), CU ? CU.receiverWords({ ...f, kind: "misplaced" }) : ""];
    case "other_floor": return [name(f), t("Placed on floor {placed}, yet it hears the robovac on floor {here} about as strongly as the receivers placed there. It may be on the wrong floor, or an open stairwell carries its signal.",
      { placed: (f.placed || {}).floor_id, here: (f.found || {}).floor_id })];
    case "weak": return [name(f), t("About {db} dB weaker than its distance allows at every spot the robovac stood ({n} spots). Something may shield it, its antenna may face away, or it may hang somewhere else than the map has it: have a look.",
      { db: e.weaker_db, n: e.spots })];
    case "weak_side": return [name(f), (e.rooms || []).length
      ? t("About {db} dB weaker than its distance allows toward {rooms} ({k} of {n} spots), and normal elsewhere. A wall, an appliance or the way its antenna faces blocks that side: if it is a wall, draw it.",
        { db: e.weaker_db, rooms: e.rooms.join(", "), k: e.weak_spots, n: e.spots })
      : t("About {db} dB weaker than its distance allows on one side ({k} of {n} spots), and normal elsewhere. A wall, an appliance or the way its antenna faces blocks that side: if it is a wall, draw it.",
        { db: e.weaker_db, k: e.weak_spots, n: e.spots })];
    case "silent": return [name(f), t("It heard the robovac's tag at only {heard} of {n} spots within 5 m of where it is drawn. Check that it is powered and online, and that it hangs where the map has it.",
      { heard: e.heard, n: e.spots })];
    case "few_packets": return [name(f), t("It catches about {per} of the tag's packets a minute where the other receivers catch about {others}. Check its Bluetooth scan settings (scanning all the time) and that it is not overloaded.",
      { per: e.per_min, others: e.others_per_min })];
    case "no_room": return [t("Floor with no room"), (f.rooms || []).length
      ? t("The robovac drives here (about {area} m², {cleans} cleans) but no room is drawn here. Draw a room, or extend {rooms} over it.",
        { area: e.area_m2, cleans: e.cleans, rooms: f.rooms.join(", ") })
      : t("The robovac drives here (about {area} m², {cleans} cleans) but no room is drawn here. Draw a room over it.",
        { area: e.area_m2, cleans: e.cleans })];
    case "edge_out": return [(f.rooms || [])[0] || t("Floor with no room"), t("The robovac drives up to {past} m past this room's edge. Its wall is probably drawn too far in: move it out.",
      { past: e.past_m })];
    case "cal_label": return [t("Calibration points"), tn(e.points, "{n} calibration point is named {label} but lies in {drawn}, where the robovac stood too: {ids}. Check it in Calibration; nothing here changes it.",
      "{n} calibration points are named {label} but lie in {drawn}, where the robovac stood too: {ids}. Check them in Calibration; nothing here changes them.",
      { label: f.label_room, drawn: f.drawn_room, ids: ids(f) })];
    case "cal_pull": return [String(f.label || "").replace(/^\[auto\]\s*/, "") || t("Calibration points"), e.other_floor
      ? t("The robovac's readings on another floor match its points better than the points where it stood ({spots} spots). They may have been taken while it was somewhere else.", { spots: e.spots })
      : t("The robovac's readings {away} m away match its points better than the points where it stood ({spots} spots). They may have been taken while it was somewhere else.", { away: e.away_m, spots: e.spots })];
    case "opening": return [t("{a} and {b}", pair(f)), t("The robovac goes through here between {a} and {b} ({n} times). Is this a door, an open space, or a wall?",
      { ...pair(f), n: e.crossings })];
    case "door_missing": return [t("{a} and {b}", pair(f)), t("The robovac goes through the wall \"{wall}\" between {a} and {b} ({n} times). Is there a door or an opening here?",
      { ...pair(f), wall: (f.barrier || {}).name || "", n: e.crossings })];
    case "open_space": return [t("{a} and {b}", pair(f)), t("The robovac crosses freely between {a} and {b} along {span} m ({n} times). Is this one open space?",
      { ...pair(f), span: e.span_m, n: e.crossings })];
    case "door_unused": return [t("{a} and {b}", pair(f)), t("PadSpan has \"{wall}\" between {a} and {b} as a door or an opening, but the robovac never went through it in {n} cleans of both rooms. Is it usually closed?",
      { ...pair(f), wall: (f.barrier || {}).name || "", n: e.cleans })];
    default: return [String(f.kind || ""), ""];
  }
}

/** A door question's answers, [answer, words], by kind. */
export function answers(f){
  if (f.kind === "open_space") return [["open_space", t("One open space, keep both rooms")], ["merge", t("Merge the two rooms")],
    ["wall", t("A wall, leave it")], ["later", t("Not sure, ask later")]];
  if (f.kind === "door_unused") return [["door_closed", t("Usually closed")], ["door_open", t("Open")],
    ["wall", t("A wall, leave it")], ["later", t("Not sure, ask later")]];
  return [["door_open", t("Door, usually open")], ["door_closed", t("Door, usually closed")], ["open_space", t("Open space")],
    ["wall", t("A wall, leave it")], ["later", t("Not sure, ask later")]];
}

/** Its own refusals (padspan_ha/vacuum_found_act); any other code is the card's words. */
export const FOUND_REFUSED = {
  not_found: () => t("That is no longer in the list: it has been read again."),
  backup_failed: () => t("The map could not be backed up, so nothing was changed."),
  no_apply: () => t("Only a receiver's place can be moved from here."),
  no_answer: () => t("Only a door or an opening takes an answer here."),
  undo_later_first: () => t("A later answer changed the same wall: undo that one first."),
};

const DONE = {
  door_open: () => t("door, usually open"), door_closed: () => t("door, usually closed"), open_space: () => t("one open space"),
  merge: () => t("merge the rooms"), wall: () => t("a wall"),
};

/** The section. kit: the card's {mk, button, doing, call, C, api}; s: its status; st: its state (keeps the read). */
export function foundPart(kit, s, st){
  const { mk, button, doing, call, C, api } = kit;
  if (!(s && s.beacon && s.beacon.on)) return null;
  const mem = st.foundMem || (st.foundMem = { r: null, rev: undefined, at: 0, busy: false, failed: false });
  const rev = s.beacon.rev;
  const now = Date.now();
  if (!mem.busy && (mem.rev === undefined || (rev !== mem.rev && now - mem.at >= READ_EVERY_MS))) {
    mem.busy = true; mem.at = now; mem.rev = rev;
    doing(async () => {
      try { mem.r = await call("vacuum_findings", { card: true }); mem.failed = false; }
      catch (e) { mem.failed = true; throw e; }
      finally { mem.busy = false; }
      return null;
    })();
  }
  const r = mem.r;
  if (!r || !r.found_on) return null;
  const act = (data, ok) => doing(async () => {
    try { mem.r = await call("vacuum_found_act", data); }
    catch (e) {
      if (e && e.code === "not_found") mem.rev = undefined;            // read the list again when drawn next
      if (e && FOUND_REFUSED[e.code]) throw new Error(FOUND_REFUSED[e.code]());
      throw e;
    }
    return ok;
  });
  const box = mk("div");
  box.setAttribute("data-robovac", "found");
  box.appendChild(mk("div", C.h, t("What the robovac found")));
  box.appendChild(mk("div", C.muted, t("From where the robovac really was while it cleaned, and what each receiver heard there. Nothing changes unless you choose it, and calibration is never changed here.")));
  const list = r.found || [];
  if (!list.length) box.appendChild(mk("div", "font-size:12px;margin-top:6px", (r.spots || 0) > 0
    ? t("Nothing to fix so far. More cleans with the Beacon improvement program on make this surer.")
    : t("Nothing yet: the robovac needs a few cleans with the Beacon improvement program on.")));
  for (const f of list) {
    const [title, text] = words(f);
    const card = mk("div", "margin-top:10px;padding:10px;border:1px solid rgba(251,191,36,.35);border-radius:10px");
    card.setAttribute("data-found", f.id);
    card.appendChild(mk("div", "font-weight:700;font-size:13px", title));
    card.appendChild(mk("div", "font-size:12px;margin-top:2px", text));
    if (f.kind === "open_space") card.appendChild(mk("div", C.muted, t("Keeping both rooms is usually best: PadSpan stops treating the line between them as a wall and still names each room.")));
    card.appendChild(mk("div", C.muted, (SURE[f.confidence] || SURE.low)()));
    const row = mk("div", C.row);
    if (f.group === "doors") {
      for (const [a, w] of answers(f)) {
        const b = button(w, act({ finding_id: f.id, action: "answer", answer: a }, a === "merge"
          ? t("Noted. Merge them in Mapping: rooms are never merged by themselves.") : t("Thanks, noted")), a !== "later" && a !== "wall");
        b.setAttribute("data-answer", a);
        row.appendChild(b);
      }
    } else if (kit.openCleanup && (f.group === "placement" || f.kind === "cal_pull")) {
      // Changed on the Cleanup card only: what the change does, the backup and the Undo are there.
      const b = button(t("Open Cleanup"), kit.openCleanup, true);
      b.setAttribute("data-cleanup-open", f.id);
      row.appendChild(b);
    }
    if (!(api && api.kiosk)) {
      const a = mk("a", "font-size:12px;color:#5eead4;align-self:center", t("Show me"));
      a.href = showLink(f);
      row.appendChild(a);
    }
    const ig = button(t("Ignore"), act({ finding_id: f.id, action: "ignore" }, null));
    ig.setAttribute("data-ignore", f.id);
    row.appendChild(ig);
    card.appendChild(row);
    box.appendChild(card);
  }
  const done = (r.done || []).filter(d => d.undo);
  if (done.length) {
    box.appendChild(mk("div", "font-size:12px;font-weight:700;margin-top:12px", t("Changed from here")));
    for (const d of done) {
      const row = mk("div", C.row);
      row.append(mk("span", "font-size:12px", d.action === "apply" ? t("{what}: moved where the robovac found it", { what: d.label || "" })
        : t("{what}: {answer}", { what: d.label || "", answer: DONE[d.answer] ? DONE[d.answer]() : String(d.answer || "") })),
      button(t("Undo"), act({ finding_id: d.id, action: "undo" }, t("Undone"))));
      row.lastChild.setAttribute("data-undo", d.id);
      box.appendChild(row);
    }
  }
  return box;
}
