// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The trial's end card (the owner's plan, 2026-11-24): "a card for 7 days before, and the day, a trial ends. It shows
// what that house used and the price, with one button, and 'No thanks' is respected."
//
// When: to an install whose key is a PadSpan Pro trial that still runs (settings.license_is_trial, pro_active), at most
// twice, on the Overview (panel.js _trialEndCard, one card per page load like the others):
//   week  once in the last 7 days before the trial's Pro features stop;
//   day   once on the last day (the reader's own calendar day).
// The day they stop is the backend's (settings.pro_stops_at: the key's expiry plus the grace every key gets,
// ws_common.PRO_GRACE_DAYS), so the card says the true day. Each flag (trial_end_week_done, trial_end_day_done) is
// saved the moment that card first shows, so it really is once. "No thanks" (trial_end_no_thanks) keeps the last
// day's away too; ✕ only takes the card away for this page. A key the backend doesn't send (an older one) reads as
// "not known", never as "due". An administrator only, live data only, never on a kiosk or a wall screen. A trial
// extended past the window, or bought (no longer a trial), shows nothing.
//
// What: the day, what this house used that stops then (padspan_ha/trial_end_used, trial_end.py: at most MAX_NAMED,
// most significant first; nothing known: editions.js PRO_LAPSE_LIST, proPitch's own list), that nothing is lost, the
// price (editions.js, so it is right on both sides of the December 16 switch), one button to the site, No thanks.
// Counted in the usage report when it is on: shown_week, shown_day, buy, no_thanks (telemetry.TRIAL_END_CARD_WORDS).
//
// Pure rules take `now` (ms); nothing here reads the clock but overviewCard's default (tests/js/trial_end.mjs).
const { t, tn, currentLanguage } = await import(`./i18n.js${new URL(import.meta.url).search}`);
const ED = await import(`./editions.js${new URL(import.meta.url).search}`);
const TRIAL = await import(`./trial_offer.js${new URL(import.meta.url).search}`).catch(() => null);

export const WEEK_MS = 7 * 24 * 3600 * 1000;
export const MAX_NAMED = 4;
// trial_end.py USED_WORDS, the same order: most significant first (tests/test_trial_end.py holds them equal).
export const USED_WORDS = Object.freeze(["furnish", "fixture_shapes", "audio", "vacuum", "people_3d", "showcase",
  "lighting", "wall_dim", "climate", "vacation", "alarm", "forensics", "locate", "busy_times", "wifi", "timetravel",
  "maps", "looks", "atlas_overview"]);
// telemetry.TRIAL_END_CARD_WORDS: each sent as "trial_end_card:<word>".
export const TRIAL_END_EVENTS = Object.freeze(["shown_week", "shown_day", "buy", "no_thanks"]);
const FLAGS = ["trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks"];

/** When the trial's Pro features stop (ms), from settings.pro_stops_at; null when not said or not readable. */
export function stopsAt(settings) {
  const v = settings && settings.pro_stops_at;
  const ms = typeof v === "string" && v ? Date.parse(v) : NaN;
  return Number.isFinite(ms) ? ms : null;
}

/** The last day the features work, in the reader's calendar: the day of the last moment before they stop. */
export function lastDay(stopMs) {
  return new Date(stopMs - 1);
}

function _sameDay(a, b) {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

/** "week", "day" or null: where `now` falls against a running trial's end. Flags aside. */
export function trialEndPhase(settings, now) {
  const s = settings || {};
  if (s.license_is_trial !== true || s.pro_has_key !== true || s.pro_active !== true) return null;
  const stop = stopsAt(s);
  if (stop === null || now >= stop || now < stop - WEEK_MS) return null;
  return _sameDay(new Date(now), lastDay(stop)) ? "day" : "week";
}

/** "week" or "day" when that card is due now, else null: its phase, its flag not saved, No thanks not said, and every
 *  flag known (an older backend sends none: never due). */
export function trialEndDue(settings, now) {
  const s = settings || {};
  if (!FLAGS.every(k => typeof s[k] === "boolean")) return null;
  if (s.trial_end_no_thanks) return null;
  const phase = trialEndPhase(s, now);
  if (phase === "week") return s.trial_end_week_done ? null : "week";
  if (phase === "day") return s.trial_end_day_done ? null : "day";
  return null;
}

/** What to name: [{id, n}] — this house's own (`used`, the backend's {word: count}), known words only, most
 *  significant first, at most MAX_NAMED; with none, PRO_LAPSE_LIST for this build (n 0: no count). */
export function namedItems(settings, used) {
  const u = used && typeof used === "object" ? used : {};
  const mine = USED_WORDS.filter(w => Number.isInteger(u[w]) && u[w] > 0).slice(0, MAX_NAMED).map(id => ({ id, n: u[id] }));
  if (mine.length) return mine;
  return ED.proLapseList(settings).map(i => ({ id: i.id, n: 0 }));
}

/** One thing that stops, in the panel's language. A count where it has one. */
export function phrase(id, n = 0) {
  switch (id) {
    case "furnish": return n > 0 ? tn(n, "Furnish (1 piece of furniture)", "Furnish ({n} pieces of furniture)") : t("Furnish");
    case "fixture_shapes": return n > 0 ? tn(n, "fixture shapes on 1 light", "fixture shapes on {n} lights") : t("fixture shapes");
    case "audio": return t("Audio");
    case "vacuum": return t("Robot vacuum");
    case "people_3d": return t("people in the 3D house");
    case "showcase": return t("Showcase");
    case "lighting": return t("Advanced smart lighting");
    case "wall_dim": return t("the wall screen's night dimming");
    case "climate": return t("Climate & air quality");
    case "vacation": return t("Vacation Mode & presets");
    case "alarm": return t("Alarm & security");
    case "forensics": return t("Forensics recording");
    case "locate": return t("Locate");
    case "busy_times": return t("Busy Times");
    case "wifi": return t("Wi-Fi coverage");
    case "timetravel": return t("Full house activity");
    case "maps": return t("Advanced map creation");
    case "looks": return t("the Looks pack's themes");
    case "atlas_overview": return t("the Atlas as your Overview");
    case "editor_3d": return t("the 3D editor");
    default: return "";
  }
}

/** "a, b and c" in the panel's language (English as PadSpan writes it, with no comma before "and"). */
export function andList(words) {
  const w = words.filter(Boolean);
  try {
    const lang = currentLanguage();
    if (lang !== "en" && typeof Intl !== "undefined" && Intl.ListFormat) return new Intl.ListFormat(lang, { style: "long", type: "conjunction" }).format(w);
  } catch (_) { /* below */ }
  return w.length < 2 ? w.join("") : w.slice(0, -1).join(", ") + " and " + w[w.length - 1];
}

/** The price, from editions.js: until December 15 a year or Pro for life, from December 16 the two-year pass or a year. */
export function priceText(now) {
  if (ED.proLifetimeOpen(now)) {
    const life = ED.proLifetimeLaunch(now) ? ED.PRO_LIFETIME_LAUNCH_PRICE : ED.PRO_LIFETIME_FULL_PRICE;
    return t("PadSpan Pro is {year}, or {life} once for life (sold until December 15).", { year: ED.proPrice(now), life });
  }
  return t("PadSpan Pro is {pass} for two years, or {year}.", { pass: ED.PRO_PASS_PRICE, year: ED.proPrice(now) });
}

/** Every sentence of the card, pure: {title, stops, kept, price, buy, no}. `used`: the backend's answer, or null while
 *  it is not in (no list yet) — {} or a failed read names the general list. */
export function cardTexts(settings, phase, used, now) {
  const stop = stopsAt(settings);
  const date = stop === null ? "" : lastDay(stop).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
  return {
    title: phase === "day" ? t("Your PadSpan Pro trial ends today") : t("Your PadSpan Pro trial ends on {date}", { date }),
    stops: used === null ? "" : t("When it ends, these stop: {list}.", { list: andList(namedItems(settings, used).map(i => phrase(i.id, i.n))) }),
    kept: t("Nothing is lost: everything you set up stays here and comes back as you left it when you buy. Presence tracking stays free."),
    price: priceText(now),
    buy: t("Keep PadSpan Pro"),
    no: t("No thanks"),
  };
}

// ── The card, once per page load ────────────────────────────────────────────
let _shown = null;      // the phase shown on this page ("week" | "day"), so a redraw keeps it
let _hidden = false;    // ✕ or No thanks on this page
let _used = null;       // padspan_ha/trial_end_used's answer ({word: n}); {} when it failed
let _asked = false;

/** For the tests and a fresh page. */
export function _reset() { _shown = null; _hidden = false; _used = null; _asked = false; }

const _admin = (ctx) => !!(ctx.hass && ctx.hass.user && ctx.hass.user.is_admin);
const _call = (ctx, type, data) => (ctx.actions.wsCall ? ctx.actions.wsCall(type, data || {}) : ctx.actions.callWS({ type, ...(data || {}) }));
const _tell = (ctx, word) => { try { if (ctx.actions.telemetryEvent) ctx.actions.telemetryEvent("trial_end_card:" + word); } catch (_) { /* a courtesy */ } };
const _rerender = (ctx) => { try { ctx.actions.renderRooms(); } catch (_) { /* nothing to draw */ } };
const _save = (ctx, flags) => {
  Promise.resolve(_call(ctx, "padspan_ha/settings_set", flags))
    .then(r => { if (r && r.settings) ctx.state.settings = r.settings; })
    .catch(() => { /* this page only */ });
};

/** The Overview's card, or null. `opts.kiosk`: a kiosk or a wall screen (the panel's own test). */
export function overviewCard(ctx, now = Date.now(), opts = {}) {
  const st = ctx && ctx.state;
  const settings = st && st.settings;
  if (!settings || _hidden || opts.kiosk || (st && st.kioskMode) || !_admin(ctx)) return null;
  if (!st._dataModeKnown || st.dataMode !== "live") return null;
  if (!_shown) {
    const due = trialEndDue(settings, now);
    if (!due) return null;
    _shown = due;
    _save(ctx, due === "week" ? { trial_end_week_done: true } : { trial_end_day_done: true });
    _tell(ctx, "shown_" + due);
  } else if (trialEndPhase(settings, now) === null) {
    return null;     // bought, extended or ended while this page was open
  }
  if (!_asked) {
    _asked = true;
    Promise.resolve(_call(ctx, "padspan_ha/trial_end_used"))
      .then(r => { _used = (r && r.used && typeof r.used === "object") ? r.used : {}; _rerender(ctx); })
      .catch(() => { _used = {}; _rerender(ctx); });
  }
  const { el } = ctx.helpers;
  const words = cardTexts(settings, _shown, _used, now);
  const hide = () => { _hidden = true; _rerender(ctx); };
  const card = el("div", { "data-trial-end": "card",
    style: "background:#0a1f14;border:1px solid #1a4228;border-radius:8px;padding:10px 14px;margin-bottom:12px" });
  const close = el("button", { class: "btn inline", "data-trial-end": "close", title: t("Hide this"),
    style: "margin-left:auto;font-size:12px;padding:0 8px;color:#94a3b8" }, "✕");
  close.addEventListener("click", hide);
  card.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:4px" }, [
    el("div", { "data-trial-end": "title", style: "font-weight:700;font-size:13px;color:#52b788" }, words.title), close]));
  if (words.stops) card.appendChild(el("div", { "data-trial-end": "stops", style: "font-size:12px;color:#cbd5e1;line-height:1.55" }, words.stops));
  card.appendChild(el("div", { "data-trial-end": "kept", style: "font-size:12px;color:#94a3b8;line-height:1.55" }, words.kept));
  card.appendChild(el("div", { "data-trial-end": "price", style: "font-size:12px;color:#cbd5e1;line-height:1.55;margin-bottom:8px" }, words.price));
  // A page that fills the screen can't close the tab a link opens: say where instead (trial_offer.js newTabOk).
  let tabOk = true;
  try { tabOk = !TRIAL || !TRIAL.newTabOk || TRIAL.newTabOk(!!(st && st.kioskMode)); } catch (_) { tabOk = true; }
  const buy = tabOk
    ? el("a", { class: "btn inline", "data-trial-end": "buy", href: ED.BUY_URL, target: "_blank", rel: "noopener",
        style: "background:#0a2a1a;border-color:#52b788;color:#52b788;font-weight:700;text-decoration:none" }, words.buy)
    : el("span", { "data-trial-end": "buy-text", style: "font-size:12px;color:#52b788;font-weight:600;align-self:center" }, t("At padspan.traks.ca"));
  if (tabOk) buy.addEventListener("click", () => _tell(ctx, "buy"));
  const no = el("button", { class: "btn inline", "data-trial-end": "no", style: "color:#94a3b8" }, words.no);
  no.addEventListener("click", () => { _tell(ctx, "no_thanks"); _save(ctx, { trial_end_no_thanks: true }); hide(); });
  card.appendChild(el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, [buy, no]));
  return card;
}
