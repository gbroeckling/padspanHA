// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The rooms a plan's correction learns from (scan_correct.py "Several rooms"; the owner's pick by form, 2026-12-20:
// "Learn the stretch from several rooms"). One room can't check its own stretch, so where other scanned rooms bear on
// the plan the correction card (scan_correct.js) lists them: each room, its scan, its true size, what it says of the
// plan on its own (size and stretch), and a tick. The rooms together are said by the card's own words, with how sure
// they are: from one room, not yet confirmed; confirmed by N rooms (confirmed here). A room that disagrees with the
// rest is named with what each says; leaving it out is the owner's tick, never done for him. A scan of a room the plan
// was not corrected from checks the correction already made: "agrees within 2%", or "says the plan is still 6% too tall".
// Also the room picked for a scan at its upload ("Which room is this?"), where the card can't use it as traced: one
// plain line (pickLine). And where the scans go (scan_correct.py "Where a scan lies", 2026-12-29): a placed scan carried
// with the plan, its turn kept, said with how far it moves; a scan used but not placed yet left as it is, with a way to
// place it (placingBlock); the scan laid afresh where ways of laying it tie, each drawn with its own picture, his to pick
// (laysBlock); and what a correction did with this scan, beside its Undo (placedWords).
// Its words are the "lineup" group's (scripts/i18n_coverage.py), as "plans" is near its budget.

const V = new URL(import.meta.url).search;
const PM = await import(`./plan_measure.js${V}`);
const { t } = await import(`./i18n.js${V}`);

const sizePct = (sz) => Math.round(Math.abs(1 / sz.overall - 1) * 100);
const tall = (sz) => sz.stretch > 1;
const stretchPct = (sz) => Math.round(Math.abs((tall(sz) ? sz.stretch : 1 / sz.stretch) - 1) * 100);

/** What a room says of the plan's size, in a few words (scan_correct.size_said's `overall`). */
export function sizeBit(sz) {
  const pct = sizePct(sz);
  return pct < 1 ? t("the right size") : sz.overall < 1 ? t("{pct}% too big", { pct }) : t("{pct}% too small", { pct });
}

/** ...and of its stretch. */
export function stretchBit(sz) {
  if (!sz.stretched) return t("no stretch");
  const pct = stretchPct(sz);
  return tall(sz) ? t("{pct}% too tall", { pct }) : t("{pct}% too wide", { pct });
}

/** The stretch several rooms say together, confirmed (size_said's `rooms` and `agree`); null for one room (the card
 *  says it is not yet confirmed) and where the rooms disagree (the disagreement is said under the rooms). */
export function confirmed(sz) {
  if (!sz || !(sz.rooms > 1) || sz.agree === false) return null;
  const n = sz.rooms, pct = stretchPct(sz);
  if (!sz.stretched) return t("No stretch: confirmed by {n} rooms.", { n });
  return tall(sz) ? t("Drawn {pct}% too tall for its width: confirmed by {n} rooms.", { pct, n })
    : t("Drawn {pct}% too wide for its height: confirmed by {n} rooms.", { pct, n });
}

/** A plan corrected before, checked by this scan (the server's `check`): it agrees, or what it says is still off. */
export function checkLine(ctx, pv) {
  const c = pv && pv.check;
  if (!c) return null;
  const sz = c.size || { overall: 1, stretch: 1, stretched: false };
  let w;
  if (c.agrees) w = t("Checked against the plan's correction: this scan agrees within {pct}%.", { pct: Math.max(1, Math.ceil(Number(c.off_pct) || 0)) });
  else if (sz.stretched) {
    w = tall(sz) ? t("Checked against the plan's correction: this scan says the plan is still {pct}% too tall.", { pct: stretchPct(sz) })
      : t("Checked against the plan's correction: this scan says the plan is still {pct}% too wide.", { pct: stretchPct(sz) });
  } else {
    w = sz.overall < 1 ? t("Checked against the plan's correction: this scan says the plan is still {pct}% too big.", { pct: sizePct(sz) })
      : t("Checked against the plan's correction: this scan says the plan is still {pct}% too small.", { pct: sizePct(sz) });
  }
  return ctx.helpers.el("div", { "data-scanfix": "check", style: "margin:6px 0;font-size:13px;line-height:1.5;color:" + (c.agrees ? "#52b788" : "#f59e0b") }, w);
}

/** The rooms the correction learns from (the server's `rooms_used`), each with its tick, and what they disagree on;
 *  null with one room. `s`: the card's state (its leaveOut, the rooms unticked); `reload`: ask the server again; `tell`:
 *  the card's usage-report word (a room unticked). The last room ticked can't be unticked: a correction needs a room. */
export function block(ctx, s, pv, reload, tell) {
  const rooms = Array.isArray(pv && pv.rooms_used) ? pv.rooms_used : [];
  if (rooms.length < 2) return null;
  const { el } = ctx.helpers, L = (m) => PM.lengthText(m, PM.feetOn(ctx)), ticked = rooms.filter(r => r.used).length;
  const box = el("div", { "data-scanfix": "rooms", style: "margin:8px 0" }, [
    el("div", { style: "font-size:13px;font-weight:600;color:#e2e8f0" }, t("The scanned rooms on this plan, and what each says of it:"))]);
  const list = el("ul", { style: "list-style:none;margin:4px 0;padding:0;font-size:13px;color:#cbd5e1" });
  for (const r of rooms) {
    const tick = el("input", { type: "checkbox", "data-scanfix": "room-use", "aria-label": t("Use {room}", { room: r.room }) });
    tick.checked = !!r.used;
    if (s.busy || (r.used && ticked < 2)) tick.disabled = true;
    tick.addEventListener("change", () => {
      if (s.busy) return;
      const out = new Set(s.leaveOut || []);
      if (tick.checked) out.delete(r.room); else { out.add(r.room); tell("room_unticked"); }
      // Another set of rooms may settle the way round, or leave it open: asked again, not carried over.
      Object.assign(s, { leaveOut: [...out], turn: false, turnPicked: false });
      reload();
    });
    const sz = r.size || { overall: 1, stretch: 1, stretched: false }, m = r.scan_m || [0, 0];
    const what = r.open ? t("it could lie either way round, so it can't say the stretch")
      : r.stretch ? `${sizeBit(sz)}, ${stretchBit(sz)}` : `${sizeBit(sz)}; ${t("not a rectangle along the picture, so it can't say the stretch")}`;
    list.appendChild(el("li", { "data-scanfix": "room-row", style: "display:flex;gap:6px;align-items:flex-start;margin:3px 0" + (r.disagrees ? ";color:#f59e0b" : "") }, [
      tick, el("span", {}, t("{room} ({scan}), {a} by {b}: {what}", { room: r.room, scan: r.scan, a: L(m[0]), b: L(m[1]), what }))]));
  }
  box.appendChild(list);
  const j = pv.joint || {}, off = rooms.filter(r => r.disagrees);
  if (off.length) {
    const said = rooms.filter(r => r.used && !r.open);
    const onStretch = off.some(r => Array.isArray(r.apart_pct) && (r.apart_pct[1] || 0) > (r.apart_pct[0] || 0));
    const each = said.map(r => t("{room} says {what}", { room: r.room, what: onStretch && r.stretch ? stretchBit(r.size) : sizeBit(r.size) })).join(", ");
    box.appendChild(el("div", { "data-scanfix": "rooms-disagree", style: "font-size:13px;color:#f59e0b;line-height:1.5;margin-top:4px" }, [
      el("div", {}, t("The rooms disagree: {each}.", { each })),
      el("div", {}, j.worst ? t("{room} is off the most: if it was scanned or traced wrong, untick it to leave it out.", { room: j.worst })
        : t("One of them is off: untick the one scanned or traced wrong to leave it out, or check both."))]));
  }
  return box;
}

/** The other scans of the floor nothing ties to a room (the server's `unplaced`: no room picked at their upload, not
 *  placed, no correction made from them). A scan joins a correction only by where it is, never by its name (review
 *  2026-12-22 B6), so each is named here with a way to pick its room: `openScan(id)` opens that scan's own check, which
 *  asks which room it is of. null with none. */
export function unplacedBlock(ctx, pv, openScan) {
  const scans = Array.isArray(pv && pv.unplaced) ? pv.unplaced : [];
  if (!scans.length) return null;
  const { el } = ctx.helpers;
  return el("div", { "data-scanfix": "unplaced", style: "margin:6px 0;font-size:13px;line-height:1.5;color:#cbd5e1" },
    scans.map(u => el("div", { "data-scanfix": "unplaced-row", style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:2px 0" }, [
      el("span", {}, t("{scan} isn't used here: nothing says which room it is of, and its name alone can't.", { scan: u.scan || u.scan_id })),
      PM.btn(ctx, t("Pick its room"), () => openScan(u.scan_id), { attrs: { "data-scanfix": "unplaced-open" } })])));
}

/** The room picked for this scan at its upload, where the card can't use it as traced (the server's `pick`): read from
 *  the house's own outline on this plan, or gone since (renamed or removed) and the room found as before. null else. */
export function pickLine(ctx, pv) {
  const p = pv && pv.pick;
  if (!p || !p.state || p.state === "traced") return null;
  const w = p.state === "gone" ? t("{room} was picked for this scan when it was added, but the house has no room of that name any more (renamed or removed), so the room is found as before.", { room: p.room })
    : p.state === "nowhere" ? t("No plan of this floor has {room} traced; its shape from the house is used.", { room: p.room })
      : t("{room} isn't traced on this plan; its shape from the house is used.", { room: p.room });
  return ctx.helpers.el("div", { "data-scanfix": "pick", style: "margin:6px 0;font-size:13px;line-height:1.5;color:" + (p.state === "gone" ? "#f59e0b" : "#cbd5e1") }, w);
}

/** Where the scans go (the server's `placing`, scan_correct._where_scans_go): a placed scan is carried with the plan, its
 *  turn kept, said with how far it moves; a scan used for the plan's size but not placed in the house yet is left where it
 *  is, named with a way to place it (`openScan(id)`, its own check, whose press lays it). null with nothing to say. */
export function placingBlock(ctx, pv, openScan) {
  const pl = pv && pv.placing;
  if (!pl) return null;
  const { el } = ctx.helpers, L = (m) => PM.shortLengthText(m, PM.feetOn(ctx)), rows = [], own = pl.scan || {};
  if (own.why === "carried" && own.moved_m != null) {
    rows.push(el("div", { "data-scanfix": "placing-own" }, t("This scan moves {d} with the plan, its turn kept.", { d: L(own.moved_m) })));
  } else if (own.why === "laid" && own.moved_m != null) {        // placed, but not on this room yet: laid on it, and how far
    rows.push(el("div", { "data-scanfix": "placing-own" }, t("This scan is laid afresh: turned {deg}°, moved {d}.", { deg: Math.round(Math.abs(own.turned_deg || 0)), d: L(own.moved_m) })));
  }
  for (const o of pl.others || []) {
    rows.push(el("div", { "data-scanfix": "placing-carried" }, t("{scan} moves {d} with the plan, its turn kept.", { scan: o.scan || o.scan_id, d: L(o.moved_m || 0) })));
  }
  for (const u of pl.left || []) {
    rows.push(el("div", { "data-scanfix": "placing-left", style: "display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:2px 0" }, [
      el("span", {}, t("{scan} isn't placed in the house yet, so this correction leaves it where it is.", { scan: u.scan || u.scan_id })),
      PM.btn(ctx, t("Place it"), () => openScan(u.scan_id), { attrs: { "data-scanfix": "placing-open" } })]));
  }
  return rows.length ? el("div", { "data-scanfix": "placing", style: "margin:6px 0;font-size:13px;line-height:1.5;color:#cbd5e1" }, rows) : null;
}

/** The scan laid afresh where ways of laying it on its room tie (the server's `lays`, `which_lay`): each drawn
 *  (`draw(overlay)`, the card's drawing, with where the scan's own picture would lie), none picked for the owner; the
 *  correction waits for his pick. `pick`: {lay: his pick or null, set(lay)}. null with no tie. */
export function laysBlock(ctx, s, pv, draw, pick) {
  const lays = Array.isArray(pv && pv.lays) ? pv.lays : [];
  if (lays.length < 2) return null;
  const { el } = ctx.helpers;
  const side = el("div", { style: "display:flex;gap:10px;flex-wrap:wrap" });
  lays.forEach((w, i) => {
    const r = el("input", { type: "radio", name: "scanfix-lay", "data-scanfix": "lay-" + i });
    r.checked = pick.lay === w.lay;
    if (s.busy) r.disabled = true;
    r.addEventListener("change", () => { if (r.checked && !s.busy) pick.set(w.lay); });
    side.appendChild(el("label", { style: "flex:1;min-width:200px;padding:6px 8px;border:1px solid #1a4228;border-radius:6px;cursor:pointer" }, [
      el("div", { style: "display:flex;gap:6px;align-items:center;font-size:13px;font-weight:600;color:#e2e8f0" }, [r, el("span", {},
        w.placed ? t("Way {n}: where it lies now", { n: i + 1 }) : w.best ? t("Way {n}: fits the rooms best", { n: i + 1 }) : t("Way {n}", { n: i + 1 }))]),
      draw(w.overlay || {})]));
  });
  // Placed (scan_correct `placed`, re-checks of 2026-12-29 A-1 and B-1): the way it lies is picked where it fits about as
  // well as the best, said; where the fit prefers another way, both marked and nothing picked.
  const placed = lays.some(w => w.placed), differs = lays.some(w => w.best);
  return el("div", { "data-scanfix": "lays", style: "margin:8px 0" }, [
    el("div", { style: "font-size:13px;line-height:1.5;color:#fbbf24" }, placed && !differs
      ? t("The scan could lie on these rooms more than one way round. Where it lies now is marked and picked first. If it lies another way, pick that: the scan turns with it, and the plans follow.")
      : placed ? t("Where the scan lies now is not the way it fits these rooms best, so PadSpan can't tell which is right. Which way does it lie? Compare the scan's own walls and doors, drawn faintly, with the plans'.")
        : t("This scan covers the room about as well more than one way round, so PadSpan can't tell which way it lies. Which way does it lie? Compare the scan's own walls and doors, drawn faintly, with the plan's.")),
    side]);
}

/** Beside the Undo: what that correction did with this scan (scan_correct._undo_info's `placed`), or null. */
export function placedWords(placed) {
  if (placed === "carried") return t("It moved with the plan, its turn kept.");
  if (placed === "left") return t("It wasn't placed in the house yet, so it was left where it was.");
  return null;
}

/** Under both ways round, where the scan already lies on the room one way (the server's `turn_placed`): that way is
 *  picked, and the other is his to pick, the scan turned with it. */
export const placedWayHint = (ctx) => PM.MUTED(ctx, t("Picked as the scan lies on the room now. If it lies the other way, pick that: the scan turns with it."));

/** A plan that already has the size this scan says, the scan not on its room yet (the server's `placing.scan.why`
 *  "laid", with `already`): placing it is its own act (scan_correct._placed_alone, review 2026-12-29 B5), offered with
 *  its own button, `go()` its press; the way it lies asked first where ways tie (laysBlock). null otherwise. */
export function placeAlone(ctx, s, pv, go) {
  const own = (pv && pv.placing && pv.placing.scan) || {};
  if (!pv || !pv.already || own.why !== "laid") return null;
  const { el } = ctx.helpers, room = pv.room || "", ready = !pv.which_lay && !s.busy;
  return el("div", { "data-scanfix": "place-alone", style: "margin:6px 0" }, [
    el("div", { style: "font-size:13px;line-height:1.5;color:#cbd5e1" }, t("This scan isn't on {room} yet. Place it there: only the scan moves, the plan stays as it is.", { room })),
    PM.row(ctx, [PM.btn(ctx, t("Place the scan on {room}", { room }), () => { if (ready) go(); }, { primary: true, disabled: !ready, attrs: { "data-scanfix": "place-alone-go" } })]),
    ...(pv.which_lay ? [layHint(ctx)] : [])]);
}

/** After a scan was placed alone on its room (the server's `placed.room`), and beside its Undo (`undo.placed_on`). */
export const placedOnWords = (room) => t("The scan now lies on {room}.", { room });
export const placedOnUndo = (room) => t("This scan was placed on {room}.", { room });

/** A whole floor corrected together because the scan's rooms, as it lies, reach over two plans: said as where it lies,
 *  which may be wrong and is shown with its other ways (recheck 2026-12-29 A-1: "reach over two plans" was said as fact). */
export const mixedWords = () => t("As the scan lies here, some of its rooms reach over two plans, so the plans are corrected together, as one floor.");

/** Over a plan's two ways round on a whole floor, drawn but not to pick: the one rigid scan lays every plan's rooms
 *  (re-check 2026-12-29 C-f: a plan's own pick turned no scan). */
export const followsScanWords = (plan) => t("{plan}: its way round follows the scan, the one it lies in drawn picked. To change it, pick another way the scan lies.", { plan });

/** The hint under the button while the scan's way round is still to pick. */
export const layHint = (ctx) => PM.MUTED(ctx, t("Pick which way the scan lies first."));
