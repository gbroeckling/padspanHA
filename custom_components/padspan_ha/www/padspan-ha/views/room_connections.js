// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The Room connections card (room_connections.py, room_graph.py), on Mapping → Layout: which rooms a person can walk
// between, worked out from the doors, doorways, open edges and stairs drawn and the ways a robovac drove, with the
// owner's corrections. Positioning uses them only with Settings → Tracking → Positioning Choices → "Use the rooms'
// connections" on, and only where the house's own test finds them better. Its words are group mapping.
//
//   createRoomConnectionsCard(host)   {node, open()}: host {callWS(msg), toast(text, bad), errorText(e) (the host's
//                                     words for a refusal), floors() ([{id, name}], optional: the floors' names, in order),
//                                     isAdmin() (optional: false for a user who is no administrator, who sees the list
//                                     without its switches, as maps.js does Upload)}
//
// open() reads room_connections_get; each change is one room_connections_set, and the card is drawn again from the
// payload it returns.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`).catch(() => ({ t: _fill }));

const S = {
  card: "background:#0a150e;border:1px solid #1b3526;border-radius:10px;padding:10px 12px;margin-top:10px",
  h: "font-size:14px;font-weight:700;margin-bottom:4px",
  sub: "font-size:13px;font-weight:700;margin-top:10px",
  muted: "font-size:12px;color:#90a4ae",
  row: "display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:6px",
  item: "border-top:1px solid #1b3526;padding:6px 0;display:flex;flex-wrap:wrap;gap:6px 10px;align-items:center",
  btn: "background:#13251a;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:6px;padding:4px 10px;font-size:12px;cursor:pointer",
  sel: "background:#0a150e;color:#e2e8f0;border:1px solid #2d5a3d;border-radius:4px;padding:3px 6px;font-size:12px",
};
const KIND = {
  door: () => t("door"),
  opening: () => t("doorway or opening"),
  passage: () => t("robovac passage"),
  loft: () => t("loft edge (seen into, not walked)"),
  stairs: () => t("stairs (bottom → top)"),
  exterior: () => t("door to outside"),
  divider: () => t("open-plan divider"),
};
const SOURCE = {
  drawn: () => t("drawn"), derived: () => t("worked out"), scan: () => t("phone scan"),
  robovac: () => t("robovac"), owner: () => t("added by you"),
};
// The kinds one opening between two rooms can be switched between (an opening marked as an open-plan divider).
// A loft edge, stairs and a door to outside keep their kind: each says more than which rooms it joins.
const SWITCH = ["door", "opening", "divider"];
const REFUSED = {
  exists: () => t("That connection is already there."),
  bad_room: () => t("Pick two different rooms."),
  too_many: () => t("There are too many connections already."),
};
const kindWords = (k) => (KIND[k] || (() => String(k || "")))();

export function createRoomConnectionsCard(host){
  const st = { busy: false, data: null, failed: false };
  const node = document.createElement("div");
  node.style.cssText = S.card;
  node.setAttribute("data-room-conn", "card");
  const mk = (tag, style, text) => { const n = document.createElement(tag); if (style) n.style.cssText = style; if (text !== undefined) n.textContent = text; return n; };
  const say = (e) => (e && REFUSED[e.code] ? REFUSED[e.code]() : host.errorText(e));
  /** One room_connections_set; the card is drawn again from what it returns. */
  const send = async (op) => {
    if (st.busy) return;
    st.busy = true;
    try {
      const res = await host.callWS({ type: "padspan_ha/room_connections_set", ...op });
      if (res && Array.isArray(res.links)) st.data = res;
    } catch (e) { host.toast(say(e), true); }
    finally { st.busy = false; draw(); }
  };
  const room = (name) => (name === (st.data && st.data.outside) ? t("Outside") : String(name || ""));
  const select = (key, options, value) => {
    const s = mk("select", S.sel);
    s.setAttribute("data-room-conn", key);
    for (const [v, label] of options) {
      const o = mk("option", null, label);
      o.value = v;
      if (v === value) o.selected = true;
      s.appendChild(o);
    }
    if (value !== undefined) s.value = value;
    return s;
  };
  const button = (text, key, fn) => {
    const b = mk("button", S.btn, text);
    b.type = "button";
    b.setAttribute("data-room-conn", key);
    b.addEventListener("click", (e) => { if (e && e.stopPropagation) e.stopPropagation(); return fn(); });
    return b;
  };

  async function load(){
    try {
      const res = await host.callWS({ type: "padspan_ha/room_connections_get" });
      st.data = res && Array.isArray(res.links) ? res : null;
      st.failed = !st.data;
    } catch (_e) { st.failed = true; }
    draw();
  }

  const canEdit = () => !host.isAdmin || host.isAdmin() !== false;

  function item(lk){
    const box = mk("div", S.item);
    box.setAttribute("data-room-conn", "link-" + lk.id);
    box.appendChild(mk("span", "font-size:13px;font-weight:600", `${room(lk.a)} ↔ ${room(lk.b)}`));
    box.appendChild(mk("span", S.muted, [kindWords(lk.kind), (SOURCE[lk.source] || (() => ""))(), lk.edited ? t("changed by you") : "",
      !canEdit() && lk.enabled === false ? t("Off") : ""].filter(Boolean).join(" · ")));
    if (!canEdit()) return box;
    const on = mk("input");
    on.type = "checkbox";
    on.checked = lk.enabled !== false;
    on.setAttribute("data-room-conn", "enabled");
    on.addEventListener("change", () => send({ do: "set", link: lk.id, enabled: !!on.checked }));
    const lab = mk("label", "font-size:12px;display:flex;align-items:center;gap:4px;cursor:pointer");
    lab.append(on, t("On"));
    box.appendChild(lab);
    if (SWITCH.includes(lk.kind) || lk.kind === "passage") {
      const kinds = (lk.kind === "passage" ? ["passage"] : []).concat(SWITCH);
      const ks = select("kind", kinds.map(k => [k, kindWords(k)]), lk.kind);
      ks.addEventListener("change", () => { if (ks.value !== lk.kind) send({ do: "set", link: lk.id, kind: ks.value }); });
      box.appendChild(ks);
    }
    if (lk.source === "owner") box.appendChild(button(t("Remove"), "remove", () => send({ do: "remove", link: lk.id })));
    else if (lk.edited) box.appendChild(button(t("Back to worked out"), "reset", () => send({ do: "reset", link: lk.id })));
    return box;
  }

  /** The house's own test, in words: whether positioning uses the connections now. */
  function testLine(d){
    const ts = d.test || {};
    if (!d.enabled) return t("Off: positioning does not use them.");
    if (d.in_use) return t("In use: your house's own test found it better ({before} of {n} right before, {after} after).", { before: ts.before ?? 0, n: ts.moves ?? 0, after: ts.after ?? 0 });
    if (ts.why === "kept") return t("Not used: your house's own test found it no better.");
    if (ts.why === "too_few") return t("Not used yet: too few calibration spots to test it.");
    return t("Not used yet: your house's own test has not looked at these connections yet.");
  }

  function draw(){
    while (node.firstChild) node.removeChild(node.firstChild);
    node.appendChild(mk("div", S.h, t("Room connections")));
    node.appendChild(mk("div", S.muted, t("Which rooms you can walk between, worked out from the doors, doorways, open edges and stairs you drew and the ways your robovac drove. Positioning can use them (Settings → Tracking → Positioning Choices → \"Use the rooms' connections\") to hold back moves between rooms with no way between them.")));
    const d = st.data;
    if (!d) { node.appendChild(mk("div", S.muted, st.failed ? t("The rooms' connections could not be read. Open Layout again to try again.") : t("Reading the rooms' connections…"))); return; }
    const test = mk("div", "font-size:12px;margin-top:6px", testLine(d));
    test.setAttribute("data-room-conn", "test");
    node.appendChild(test);
    // The links by floor (stairs under the floor at their bottom), floors in the house's order.
    const names = new Map((host.floors ? host.floors() || [] : []).map(f => [String(f.id), f.name || String(f.id)]));
    const byFloor = new Map([...names.keys()].map(id => [id, []]));
    for (const lk of d.links) {
      const f = String(lk.a_floor || "");
      if (!byFloor.has(f)) byFloor.set(f, []);
      byFloor.get(f).push(lk);
    }
    if (!d.links.length) node.appendChild(mk("div", S.muted, t("No connections yet: draw doors, doorways or stairs, or add one below.")));
    for (const [f, links] of byFloor) {
      if (!links.length) continue;
      const head = mk("div", S.sub, names.get(f) || (f === d.outside ? t("Outside") : f) || t("No floor"));
      head.setAttribute("data-room-conn", "floor-" + f);
      node.appendChild(head);
      links.forEach(lk => node.appendChild(item(lk)));
    }
    const unknown = (d.rooms || []).filter(r => r.known === false).map(r => r.name);
    if (unknown.length) {
      const u = mk("div", S.muted + ";margin-top:8px", t("No connection known for {rooms}: these rooms keep the usual rule.", { rooms: unknown.join(", ") }));
      u.setAttribute("data-room-conn", "unknown");
      node.appendChild(u);
    }
    // Add a connection: two rooms (the second may be Outside) and a kind. A robovac passage is the robovac's to find.
    if (!canEdit()) return;
    node.appendChild(mk("div", S.sub, t("Add a connection")));
    const rooms = (d.rooms || []).map(r => [r.name, r.name]);
    const a = select("add-a", rooms);
    const b = select("add-b", rooms.concat([[d.outside, t("Outside")]]));
    const kind = select("add-kind", (d.kinds || []).filter(k => k !== "passage").map(k => [k, kindWords(k)]));
    const row = mk("div", S.row);
    row.append(a, mk("span", S.muted, "↔"), b, kind, button(t("Add"), "add", () => send({
      do: "add", a: a.value, b: b.value, kind: b.value === d.outside ? "exterior" : kind.value })));
    node.appendChild(row);
    node.appendChild(mk("div", S.muted + ";margin-top:4px", t("Stairs: the room at the bottom first. Loft edge: the room that looks down first.")));
  }

  draw();
  return { node, open: load };
}
