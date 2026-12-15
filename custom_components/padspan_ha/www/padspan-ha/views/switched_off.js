// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The reminder that a receiver switched off in PadSpan still works (the owner, 2026-12-14: one left out for days hid the
// only receiver in the garage, and nothing said so). For an administrator, in live data: once a receiver has been off
// for OFF_DAYS and is still heard, one line with Turn it back on and Keep it off, on the Overview, on its row in
// Receivers and on its row in Bluetooth -> Scanners. Nothing is ever turned back on by itself.
//
// Switched off is the setting excluded_scanners (Bluetooth -> Scanners -> Exclude), and Turn it back on writes it as
// Include there does; since when, and Keep it off, is the server's excluded_since (settings_store.excluded_since_kept).

const { t, currentLanguage } = await import(`./i18n.js${new URL(import.meta.url).search}`);
const { SILENT_S, heardSources } = await import(`./status_dot.js${new URL(import.meta.url).search}`);

export const OFF_DAYS = 3;

/** What to call it: its room's receiver when it is the only one there, else its own name. */
function _name(r, radios) {
  const room = r.area_name || "";
  return room && radios.filter(x => x && x.area_name === room).length === 1 ? t("{room} receiver", { room })
    : String(r.display_name || r.name || r.source);
}

/** The receivers to remind of: [{source, name, since (ms), atLeast}]. Nothing in sample mode. One also marked lost or
 *  disabled is left out: turning it back on here would change nothing. */
export function switchedOff(state, now = Date.now()) {
  const s = (state && state.settings) || {}, snap = state && state.live && state.live.snapshot;
  if (!snap || state.dataMode !== "live") return [];
  const off = new Set(Array.isArray(s.excluded_scanners) ? s.excluded_scanners : []), since = s.excluded_since || {};
  const radios = (snap.ble && Array.isArray(snap.ble.radios)) ? snap.ble.radios.filter(Boolean) : [];
  if (!off.size) return [];
  const heard = heardSources(snap);
  return radios.filter(r => {
    const e = since[r.source];
    return off.has(r.source) && !r.lost && !r.disabled && e && !e.keep_off && now - e.since * 1000 >= OFF_DAYS * 86400000
      && (typeof r.last_heard_s === "number" ? r.last_heard_s <= SILENT_S : heard.has(r.source));
  }).map(r => ({ source: r.source, name: _name(r, radios), since: since[r.source].since * 1000, atLeast: since[r.source].at_least === true }));
}

function _date(ms, now) {
  const d = new Date(ms), year = d.getFullYear() === new Date(now).getFullYear() ? {} : { year: "numeric" };
  return d.toLocaleDateString(currentLanguage(), { month: "short", day: "numeric", ...year });
}

/** The reminder lines, one per receiver (only: one source, for its own row); null when there is nothing to say. */
export function switchedOffLines(ctx, only = null) {
  const { el } = ctx.helpers;
  if (!(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin) || ctx.state.kioskMode) return null;
  const now = Date.now();
  const list = switchedOff(ctx.state, now).filter(x => only === null || x.source === only);
  if (!list.length) return null;
  if (ctx.actions.telemetryOnce) ctx.actions.telemetryOnce("switched_off:shown");
  return el("div", { "data-switched-off": "lines", style: "display:flex;flex-direction:column;gap:6px;margin:6px 0" }, list.map(x => {
    const button = (what, label, payload, said) => {
      const b = el("button", { class: "btn tiny", "data-switched-off": what }, label);
      b.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        b.disabled = true;
        try {
          await ctx.actions.settingsSet(payload());
          if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent(what === "on" ? "switched_off:back_on" : "switched_off:keep_off");
          ctx.toast(said);
        } catch (e) {
          b.disabled = false;
          ctx.toast(t("That didn't work: {why}", { why: ctx.helpers.errorText(e) }), true);
        }
      });
      return b;
    };
    const vars = { name: x.name, date: _date(x.since, now) };
    return el("div", { "data-switched-off": x.source, style: "display:flex;align-items:center;gap:6px 10px;flex-wrap:wrap;padding:8px 12px;"
      + "border:1px solid #92400e;background:rgba(245,158,11,.08);border-radius:8px;font-size:12px;color:#e2e8f0" }, [
      el("span", { style: "flex:1 1 200px;min-width:0;overflow-wrap:anywhere;white-space:normal" }, x.atLeast
        ? t("{name} has been switched off in PadSpan since at least {date} and is still working.", vars)
        : t("{name} has been switched off in PadSpan since {date} and is still working.", vars)),
      button("on", t("Turn it back on"),
        () => ({ excluded_scanners: (ctx.state.settings.excluded_scanners || []).filter(s => s !== x.source) }),
        t("{name} is back in positioning", { name: x.name })),
      button("keep", t("Keep it off"), () => ({ excluded_keep_off: x.source }),
        t("{name} stays off. No more reminders until it is switched off again.", { name: x.name })),
    ]);
  }));
}
