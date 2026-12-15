// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// The Overview's location line (location_truth_store.py): how often PadSpan was right this week, by things whose spot
// is really known (the robovac's tag on its dock and at its stops, else the owner's calibration spots), and at most
// one thing to do about it, with a button to its place. One line, for an administrator, in Advanced and Development,
// on the live house; nothing while the checks are right, or there are too few of them. ✕ hides it for 7 days in this
// browser. It never asks about a receiver.
//
//   locationHealthLine(ctx)   the line's node, hidden until there is something to say, or null where it is never shown
//   weekWords(week)           the week in words
//   actionWords(action)       the one finding in words
//
// The answer is kept in ctx.state._locHealth for TTL_MS: the Overview is drawn again far more often than a score made
// once a day changes.

const Q = new URL(import.meta.url).search;
const { t, tn } = await import(`./i18n.js${Q}`);
const { serverText } = await import(`./ui_error.js${Q}`).catch(() => ({ serverText: (s) => String(s ?? "") }));

const TTL_MS = 10 * 60 * 1000;
const HIDE_MS = 7 * 24 * 3600 * 1000;
const HIDE_KEY = "padspan_location_line_until";

function _hiddenUntil(ctx) {
  let kept = 0;
  try { kept = Number(localStorage.getItem(HIDE_KEY)) || 0; } catch (_) { /* no storage: this page only */ }
  return Math.max(kept, ctx.state._locHealthUntil || 0);
}
function _hide(ctx) {
  if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("location_line:hidden");
  ctx.state._locHealthUntil = Date.now() + HIDE_MS;
  try { localStorage.setItem(HIDE_KEY, String(ctx.state._locHealthUntil)); } catch (_) { /* this page only */ }
}

/** "Location checks: right floor 94 %, right room 81 %, 212 checks this week". Without the room where too few checks
 *  stood in a drawn one. */
export function weekWords(w) {
  const v = { floor: w.floor_pc, room: w.room_pc, n: w.checks };
  if (w.source === "spots") {
    return w.room_pc == null ? t("Location checks on your calibration spots: right floor {floor} %, {n} spots", v)
      : t("Location checks on your calibration spots: right floor {floor} %, right room {room} %, {n} spots", v);
  }
  return w.room_pc == null ? t("Location checks: right floor {floor} %, {n} checks this week", v)
    : t("Location checks: right floor {floor} %, right room {room} %, {n} checks this week", v);
}

export function actionWords(a) {
  if (a.kind === "plan") return serverText(a.title, a.title_key, a.args);
  if (a.kind === "points") return tn(a.n, "{n} calibration point looks wrong", "{n} calibration points look wrong");
  return t("Most often wrong in {room}: right {right} of {there} times", a);
}

// The finding's button: the Cleanup card on Calibration's Model tab, or the screen Health's own buttons open.
async function _button(ctx, a) {
  const { el } = ctx.helpers;
  const make = (label, go) => el("button", { class: "btn inline", type: "button", "data-location-health": "go",
    style: "min-height:32px;padding:4px 12px;font-size:12px;margin:0", onclick: () => {
      if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("location_line:go");
      go();
    } }, label);
  if (a.go.to === "cleanup") {
    return make(t("Review them"), () => {
      ctx.state._calibTabRequest = "model";
      ctx.state._cleanupAsked = true;            // calibration.js opens the card there
      ctx.actions.showView("calibration");
    });
  }
  const H = await import(`./health.js${Q}`);
  return H.canGo(ctx, a.go) ? make(H.GO_LABELS[a.go.to], () => H.goThere(ctx, a.go)) : null;
}

async function _fill(ctx, node, res) {
  const { el } = ctx.helpers;
  const w = res && res.week;
  if (!w || w.well || node._filled) return;
  node._filled = true;
  const a = res.action;
  const button = a ? await _button(ctx, a).catch(() => null) : null;
  const no = el("button", { class: "btn inline", type: "button", "data-location-health": "hide", title: t("Hide this line for 7 days"),
    "aria-label": t("Hide this line for 7 days"), style: "flex:0 0 auto;min-width:32px;min-height:32px;padding:0 8px;margin:0;font-size:13px;color:#94a3b8",
    onclick: () => { _hide(ctx); node.remove(); } }, "✕");
  node.appendChild(el("div", { style: "flex:1 1 auto;min-width:0;min-height:32px;display:flex;align-items:center;flex-wrap:wrap;gap:4px 12px" }, [
    el("span", { style: "min-width:0;overflow-wrap:anywhere;line-height:1.5" }, [
      el("span", { "data-location-health": "score" }, weekWords(w) + "."),
      a ? el("span", { "data-location-health": "finding", style: "color:#fbbf24" }, " " + actionWords(a) + ".") : null,
    ].filter(Boolean)),
    button,
  ].filter(Boolean)));
  node.appendChild(no);
  node.style.display = "flex";
  if (ctx.actions.telemetryOnce) ctx.actions.telemetryOnce("location_line:shown");
}

export function locationHealthLine(ctx) {
  const st = ctx.state;
  if (st.complexity === "basic" || st.dataMode !== "live" || st.kioskMode || st._ovWall
      || !(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin === true) || Date.now() < _hiddenUntil(ctx)) return null;
  const node = ctx.helpers.el("div", { "data-location-health": "line", role: "note",
    style: "display:none;align-items:flex-start;gap:8px;margin:0 0 10px;padding:6px 8px 6px 12px;border-radius:8px;border:1px solid #1a4228;"
      + "border-left:3px solid #f59e0b;background:rgba(245,158,11,.06);font-size:12px;color:#cbd5e1" });
  // The answer goes to the line on screen when it comes: each drawing puts in its own.
  st._locHealthFill = (res) => { _fill(ctx, node, res).catch(() => {}); };
  const last = st._locHealth;
  if (last && last.res) st._locHealthFill(last.res);
  if (!last || Date.now() - last.at >= TTL_MS) {
    const mine = st._locHealth = { at: Date.now(), res: last ? last.res : null };
    Promise.resolve(ctx.actions.callWS({ type: "padspan_ha/location_health" }))
      .then((res) => { mine.res = res; if (st._locHealth === mine && st._locHealthFill) st._locHealthFill(res); })
      .catch(() => { /* an older backend, or no answer: no line */ });
  }
  return node;
}
