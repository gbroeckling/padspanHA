// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Parked things outside (positioning_parked_outside, parked_things.py, 2026-12-22): the things the owner chose as
// parked things, under that switch in Settings → Tracking → Positioning Choices. Only a chosen thing is ever shown
// Outside. What PadSpan's guess finds is offered as a suggestion to add, never used by itself.
//
//   parkedList(el, ws, settings, save)   the list: the chosen things, each with Remove; the suggestions, each with
//                                        Add; and any other of the house's own Bluetooth devices, from a select.
//                                        ws(msg): the panel's callWS (padspan_ha/parked_things gives the list);
//                                        save({parked_things}) with the whole map, {object key: PadSpan ID or ""}.
//
// Imports nothing but its words.

const _fill = (s, v) => s.replace(/\{(\w+)\}/g, (m, k) => (v && Object.prototype.hasOwnProperty.call(v, k) ? String(v[k]) : m));
const { t } = await import(`./i18n.js${new URL(import.meta.url).search}`).catch(() => ({ t: _fill }));

/** The parked things list, for the switch's row. Filled once padspan_ha/parked_things answers. */
export function parkedList(el, ws, settings, save) {
  const box = el("div", { "data-part": "parked-things", style: "margin:8px 0 0 24px;font-size:12px" });
  let picks = settings && settings.parked_things && typeof settings.parked_things === "object" ? { ...settings.parked_things } : {};
  let things = [];

  const put = async (next) => {
    const was = picks;
    picks = next;
    try { await save({ parked_things: next }); } catch (e) { picks = was; }
    draw();
  };
  const isPicked = (th) => Object.prototype.hasOwnProperty.call(picks, th.key)
    || (th.padspan_id && Object.values(picks).includes(th.padspan_id));
  const without = (th) => {
    const next = {};
    for (const [k, pid] of Object.entries(picks)) if (k !== th.key && !(th.padspan_id && pid === th.padspan_id)) next[k] = pid;
    return next;
  };
  const line = (th, word, onClick) => el("div", { style: "display:flex;align-items:center;gap:8px;margin:3px 0" }, [
    el("span", { style: "color:#e2e8f0" }, th.name + (th.outside ? " (" + t("outside now") + ")" : "")),
    (() => { const b = el("button", { class: "btn tiny", style: "font-size:11px;padding:1px 8px" }, word); b.addEventListener("click", onClick); return b; })(),
  ]);

  function draw() {
    box.replaceChildren();
    const mine = things.filter(isPicked);
    box.appendChild(el("div", { style: "font-weight:600;color:#e2e8f0;margin-bottom:4px" }, t("Your parked things")));
    if (!mine.length) box.appendChild(el("div", { class: "muted" }, t("None chosen yet. Until you choose one, nothing is shown as Outside.")));
    for (const th of mine) box.appendChild(line(th, t("Remove"), () => put(without(th))));
    const add = (th) => put({ ...picks, [th.key]: th.padspan_id || "" });
    const offered = things.filter((th) => th.suggested && !isPicked(th));
    if (offered.length) {
      box.appendChild(el("div", { style: "font-weight:600;color:#e2e8f0;margin:8px 0 4px" }, t("These look like parked things. Add them?")));
      for (const th of offered) box.appendChild(line(th, t("Add"), () => add(th)));
    }
    const rest = things.filter((th) => !isPicked(th) && !th.suggested);
    if (rest.length) {
      const sel = el("select", { "data-parked-add": "1", style: "max-width:60%" },
        [el("option", { value: "" }, t("Another of your devices")), ...rest.map((th) => el("option", { value: th.key }, th.name))]);
      const go = el("button", { class: "btn tiny", style: "font-size:11px;padding:1px 8px" }, t("Add"));
      go.addEventListener("click", () => { const th = rest.find((x) => x.key === sel.value); if (th) add(th); });
      box.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;margin-top:8px" }, [sel, go]));
    }
    box.appendChild(el("div", { class: "muted", style: "margin-top:6px" },
      t("Choose only things that stay where they are left, such as a car's tag. Not a phone, a watch, or a tag on keys or in a bag: in a pocket inside they sound just as faint.")));
  }

  box.appendChild(el("div", { class: "muted" }, t("Reading your devices...")));
  Promise.resolve()
    .then(() => ws({ type: "padspan_ha/parked_things" }))
    .then((r) => { things = (r && Array.isArray(r.things)) ? r.things : []; draw(); })
    .catch(() => { box.replaceChildren(el("div", { class: "muted" }, t("Your devices could not be read. Open this page again to try once more."))); });
  return box;
}
