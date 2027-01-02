// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// The trial's end card (the owner's plan, 2026-11-24): "a card for 7 days before, and the day, a trial ends. It shows
// what that house used and the price, with one button, and 'No thanks' is respected."
//
// When: to an install whose key is a PadSpan Pro trial that still works (settings.license_is_trial, pro_active), at most
// twice, on the Overview (panel.js _trialEndCard, one card per page load like the others), by the trial key's own date
// (settings.pro_ends_at, the 90 days; the owner, 2026-12-03), in the reader's calendar:
//   week  once in the 7 days before the key's date;
//   day   once on the key's date, or on any later day while Pro still works (the grace every key gets,
//         ws_common.PRO_GRACE_DAYS, until settings.pro_stops_at), so an install that missed the week still gets one.
// Each flag (trial_end_week_done, trial_end_day_done) is saved the moment that card first shows, so it really is once.
// "No thanks" (trial_end_no_thanks) keeps the day's away too; ✕ only takes the card away for this page. A key the
// backend doesn't send (an older one) reads as "not known", never as "due". An administrator only, live data only,
// never on a kiosk or a wall screen. A trial extended past the window, or bought (no longer a trial), shows nothing.
// Nor a home the licence server refused though the key is valid (editions.js HOME_STOPS): the trial didn't end.
//
// What: the key's date, when Pro really stops (pro_stops_at, the moment the Pro gate turns off), what this house used
// that stops then (padspan_ha/trial_end_used, trial_end.py: at most MAX_NAMED,
// most significant first; nothing known: editions.js PRO_LAPSE_LIST, proPitch's own list), that nothing is lost, the
// price (editions.js, so it is right on both sides of the December 16 switch), one button to the site, No thanks.
// Counted in the usage report when it is on: shown_week, shown_day, buy, no_thanks (telemetry.TRIAL_END_CARD_WORDS).
//
// Pure rules take `now` (ms); nothing here reads the clock but overviewCard's default (tests/js/trial_end.mjs).
const I18N = await import(`./i18n.js${new URL(import.meta.url).search}`);
const ED = await import(`./editions.js${new URL(import.meta.url).search}`);
const TRIAL = await import(`./trial_offer.js${new URL(import.meta.url).search}`).catch(() => null);

export const WEEK_MS = 7 * 24 * 3600 * 1000;
export const MAX_NAMED = 4;
// trial_end.py USED_WORDS, the same order: most significant first (tests/test_trial_end.py holds them equal).
export const USED_WORDS = Object.freeze(["furnish", "fixture_shapes", "audio", "vacuum", "people_3d", "showcase",
  "lighting", "wall_dim", "climate", "vacation", "alarm", "locate", "busy_times", "wifi", "timetravel", "maps", "looks",
  "atlas_overview"]);
// telemetry.TRIAL_END_CARD_WORDS: each sent as "trial_end_card:<word>".
export const TRIAL_END_EVENTS = Object.freeze(["shown_week", "shown_day", "buy", "no_thanks"]);
const FLAGS = ["trial_end_week_done", "trial_end_day_done", "trial_end_no_thanks"];

function _ms(v) {
  const ms = typeof v === "string" && v ? Date.parse(v) : NaN;
  return Number.isFinite(ms) ? ms : null;
}
/** When the trial's Pro features stop (ms), from settings.pro_stops_at; null when not said or not readable. */
export function stopsAt(settings) { return _ms(settings && settings.pro_stops_at); }
/** The trial key's own date (ms), from settings.pro_ends_at; null when not said or not readable. */
export function endsAt(settings) { return _ms(settings && settings.pro_ends_at); }

/** The calendar day a moment closes, in the reader's calendar: the day of the last moment before it (a key that ends
 *  at midnight ends on the day before). */
export function lastDay(ms) {
  return new Date(ms - 1);
}

function _day(d) { return d.getFullYear() * 10000 + d.getMonth() * 100 + d.getDate(); }
function _sameDay(a, b) { return _day(a) === _day(b); }

/** "week", "day" or null: where `now` falls against a trial still working, by its key's date. Flags aside. */
export function trialEndPhase(settings, now) {
  const s = settings || {};
  if (s.license_is_trial !== true || s.pro_has_key !== true || s.pro_active !== true) return null;
  // The trial didn't end: the licence server refused this home, and that wrote the key's date as now (the licence card
  // says what happened and what to do).
  if (ED.HOME_STOPS.includes(s.license_home_status)) return null;
  const end = endsAt(s), stop = stopsAt(s);
  if (end === null || stop === null || now >= stop) return null;
  if (_day(new Date(now)) >= _day(lastDay(end))) return "day";
  return now >= end - WEEK_MS ? "week" : null;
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

/** What to name: [{id, n}] from padspan_ha/trial_end_used's answer ({used: {word: count}, general: [word]}). This
 *  house's own (`used`), known words only, most significant first, at most MAX_NAMED; with none, the general list
 *  (PRO_LAPSE_LIST for this build), as the backend left it: without what an add-on key kept aside for the trial brings
 *  back (n 0: no count). No answer (it failed) and such a key here (settings.license_addons_kept): nothing named,
 *  rather than something that comes back. */
export function namedItems(settings, answer) {
  const a = answer && typeof answer === "object" ? answer : {};
  const u = a.used && typeof a.used === "object" ? a.used : {};
  const mine = USED_WORDS.filter(w => Number.isInteger(u[w]) && u[w] > 0).slice(0, MAX_NAMED).map(id => ({ id, n: u[id] }));
  if (mine.length) return mine;
  const list = ED.proLapseList(settings);
  if (Array.isArray(a.general)) return list.filter(i => a.general.includes(i.id)).map(i => ({ id: i.id, n: 0 }));
  if (settings && settings.license_addons_kept === true) return [];
  return list.map(i => ({ id: i.id, n: 0 }));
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

/** The language the card's words come out in: the panel's, once its translation of the card (the tips group) is
 *  loaded; else English (French and Dutch are not translated yet). Every word on the card goes by it, the list's
 *  "and" and the dates too, so a card never mixes two languages: the panel's other groups translate some of the same
 *  words ("No thanks", "Robot vacuum", "Locate"), and those stay English on an English card. */
export function cardLanguage() {
  let lang = "en";
  try { lang = I18N.currentLanguage() || "en"; } catch (_) { lang = "en"; }
  return lang !== "en" && I18N.t("Keep PadSpan Pro") !== "Keep PadSpan Pro" ? lang : "en";
}

// The card's own t() and tn(): the panel's (views/i18n.js) on a translated card, the English with its {placeholders}
// filled on an English one (cardLanguage).
const _fill = (s, vars) => String(s).replace(/\{([a-zA-Z_][a-zA-Z0-9_]*)\}/g,
  (m, k) => (vars && Object.prototype.hasOwnProperty.call(vars, k) ? String(vars[k]) : m));
function t(text, vars) { return cardLanguage() === "en" ? _fill(text, vars) : I18N.t(text, vars); }
function tn(n, one, other, vars) {
  return cardLanguage() === "en" ? _fill(n === 1 ? one : other, { n, ...(vars || {}) }) : I18N.tn(n, one, other, vars);
}

/** "a, b and c" in the card's language (English as PadSpan writes it, with no comma before "and"). */
export function andList(words) {
  const w = words.filter(Boolean);
  try {
    const lang = cardLanguage();
    if (lang !== "en" && typeof Intl !== "undefined" && Intl.ListFormat) return new Intl.ListFormat(lang, { style: "long", type: "conjunction" }).format(w);
  } catch (_) { /* below */ }
  return w.length < 2 ? w.join("") : w.slice(0, -1).join(", ") + " and " + w[w.length - 1];
}

/** A year of Pro in the panel's language: editions.js proPrice ("$45 CAD/year"), its amount said with the language's
 *  own "a year" ("$45 CAD im Jahr"); in English exactly proPrice. */
export function yearPrice(now) {
  const p = ED.proPrice(now), m = /^(.*)\/year$/.exec(p);
  return m ? t("{amount}/year", { amount: m[1] }) : p;
}

/** The price, from editions.js: until December 15 a year or Pro for life, from December 16 the two-year pass or a year,
 *  with Boxing Day's lifetime said ahead until it comes (boxingDayAhead), and on the day itself (boxingDayOpen); from
 *  PRO_LIFETIME_FROM the year, the pass and Pro for life (proLifetimeStanding; the owner, 2026-12-31). Each price with
 *  about what it is in euros and US dollars, in the card's language (editions.js withAbout). */
export function priceText(now) {
  const about = (p) => ED.withAbout(p, cardLanguage());
  const pass = about(ED.PRO_PASS_PRICE), year = about(yearPrice(now)), boxing = about(ED.PRO_LIFETIME_BOXING_PRICE);
  if (ED.boxingDayOpen(now)) return t("PadSpan Pro is {pass} for two years, or {year}. Pro for life: {life}, once, today only.", { pass, year, life: boxing });
  if (ED.proLifetimeStanding(now)) {
    return t("PadSpan Pro is {year}, {pass} for two years, or {life} once, for life.", { year, pass, life: about(ED.PRO_LIFETIME_PRICE) });
  }
  if (!ED.proPassOpen(now)) {
    const life = about(ED.proLifetimeLaunch(now) ? ED.PRO_LIFETIME_LAUNCH_PRICE : ED.PRO_LIFETIME_FULL_PRICE);
    return t("PadSpan Pro is {year}, or {life} once for life (sold until December 15).", { year, life });
  }
  const base = t("PadSpan Pro is {pass} for two years, or {year}.", { pass, year });
  return ED.boxingDayAhead(now) ? base + " " + t("Pro for life comes back for one day: Boxing Day (December 26), {price}, once.", { price: boxing }) : base;
}

const _DATE = { weekday: "long", month: "long", day: "numeric" };
/** A day ("Sunday, December 13", "Sonntag, 13. Dezember") and a time, in the card's language. */
export function dayText(d) { return d.toLocaleDateString(cardLanguage(), _DATE); }
export function timeText(d) { return d.toLocaleTimeString(cardLanguage(), { hour: "numeric", minute: "2-digit" }); }
/** The title, by the key's date against today: before it, on it, after it (in the grace days). */
export function titleText(settings, now) {
  const end = endsAt(settings);
  if (end === null) return "";
  const key = lastDay(end), today = _day(new Date(now));
  if (today === _day(key)) return t("Your PadSpan Pro trial ends today");
  const date = dayText(key);
  return today < _day(key) ? t("Your PadSpan Pro trial ends on {date}", { date }) : t("Your PadSpan Pro trial ended on {date}", { date });
}

/** The list line. "Pro keeps working until …": the moment the Pro gate turns off (pro_stops_at); its own day if that is
 *  a later day; today, the time it does, or the end of today when it turns off at midnight. With an add-on key kept
 *  aside for the trial (settings.license_addons_kept) only that moment is certain as the latest: that key comes back
 *  when the trial stops working or when the licence server refuses the trial's key (update_check.
 *  _bring_back_kept_addons), which may be at its date. So (the owner, 2026-12-03): "When it ends, these stop by
 *  <that moment> at the latest", and after the key's date "These can stop at any time now, and by <it> at the latest".
 *  Nothing named: no line. */
export function untilText(settings, now, list) {
  const stop = stopsAt(settings), end = endsAt(settings);
  if (stop === null || end === null || !list) return "";
  const today = new Date(now);
  const last = lastDay(stop);
  if (settings.license_addons_kept === true) {
    // On the switch-off day itself the key's date is long past (the grace days), so only the second line has a today.
    if (_day(today) <= _day(lastDay(end))) return t("When it ends, these stop by {date} at the latest: {list}.", { date: dayText(last), list });
    if (!_sameDay(last, today)) return t("These can stop at any time now, and by {date} at the latest: {list}.", { date: dayText(last), list });
    if (!_sameDay(new Date(stop), today)) return t("These can stop at any time now, and by the end of today at the latest: {list}.", { list });
    return t("These can stop at any time now, and by {time} today at the latest: {list}.", { time: timeText(new Date(stop)), list });
  }
  if (!_sameDay(last, today)) return t("Pro keeps working until {date}. Then these stop: {list}.", { date: dayText(last), list });
  if (!_sameDay(new Date(stop), today)) return t("Pro keeps working until the end of today. Then these stop: {list}.", { list });
  return t("Pro keeps working until {time} today. Then these stop: {list}.", { time: timeText(new Date(stop)), list });
}

/** Every sentence of the card, pure: {title, stops, kept, price, buy, no}, by today (`now`). `answer`:
 *  padspan_ha/trial_end_used's ({used, general}), or null while it is not in (no list line yet); {} when it failed. */
export function cardTexts(settings, answer, now) {
  return {
    title: titleText(settings, now),
    stops: answer === null ? "" : untilText(settings, now, andList(namedItems(settings, answer).map(i => phrase(i.id, i.n)))),
    kept: t("Nothing is lost: everything you set up stays here and comes back as you left it when you buy. Presence tracking stays free."),
    price: priceText(now),
    buy: t("Keep PadSpan Pro"),
    no: t("No thanks"),
  };
}

// ── The card, once per page load ────────────────────────────────────────────
let _shown = null;      // the card this page shows ("week" | "day"); the phase is worked out again on every draw
let _hidden = null;     // what ✕ took away on this page (its phase), or "all" after No thanks
let _answer = null;     // padspan_ha/trial_end_used's answer ({used, general}); {} when it failed
let _asked = false;

/** For the tests and a fresh page. */
export function _reset() { _shown = null; _hidden = null; _answer = null; _asked = false; }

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
  if (!settings || _hidden === "all" || opts.kiosk || (st && st.kioskMode) || !_admin(ctx)) return null;
  if (!st._dataModeKnown || st.dataMode !== "live") return null;
  // Worked out on every draw: a page left open from the week into the key's date switches to the day card, which is
  // then saved and counted as shown, as on a new page.
  const phase = trialEndPhase(settings, now);
  if (!phase || _hidden === phase) return null;     // none (bought, extended or ended while open), or ✕ on it here
  if (_shown !== phase) {
    if (trialEndDue(settings, now) !== phase) return null;   // already shown (elsewhere), or No thanks
    _shown = phase;
    _save(ctx, phase === "week" ? { trial_end_week_done: true } : { trial_end_day_done: true });
    _tell(ctx, "shown_" + phase);
  }
  if (!_asked) {
    _asked = true;
    Promise.resolve(_call(ctx, "padspan_ha/trial_end_used"))
      .then(r => { _answer = (r && typeof r === "object") ? r : {}; _rerender(ctx); })
      .catch(() => { _answer = {}; _rerender(ctx); });
  }
  const { el } = ctx.helpers;
  const words = cardTexts(settings, _answer, now);
  const hide = (all) => { _hidden = all === true ? "all" : phase; _rerender(ctx); };
  const card = el("div", { "data-trial-end": "card",
    style: "background:#0a1f14;border:1px solid #1a4228;border-radius:8px;padding:10px 14px;margin-bottom:12px" });
  const close = el("button", { class: "btn inline", "data-trial-end": "close", title: t("Hide this"),
    style: "margin-left:auto;font-size:12px;padding:0 8px;color:#94a3b8" }, "✕");
  close.addEventListener("click", () => hide(false));
  card.appendChild(el("div", { style: "display:flex;align-items:center;gap:8px;margin-bottom:4px" }, [
    el("div", { "data-trial-end": "title", style: "font-weight:700;font-size:13px;color:#52b788" }, words.title), close]));
  if (words.stops) card.appendChild(el("div", { "data-trial-end": "stops", style: "font-size:12px;color:#cbd5e1;line-height:1.55" }, words.stops));
  card.appendChild(el("div", { "data-trial-end": "kept", style: "font-size:12px;color:#94a3b8;line-height:1.55" }, words.kept));
  card.appendChild(el("div", { "data-trial-end": "price", style: "font-size:12px;color:#cbd5e1;line-height:1.55;margin-bottom:8px" }, words.price));
  // A page that fills the screen can't close the tab a link opens: say where instead (trial_offer.js newTabOk).
  let tabOk = true;
  try { tabOk = !TRIAL || !TRIAL.newTabOk || TRIAL.newTabOk(!!(st && st.kioskMode)); } catch (_) { tabOk = true; }
  const buy = tabOk
    ? el("a", { class: "btn inline", "data-trial-end": "buy", href: ED.buyUrl(settings), target: "_blank", rel: "noopener",
        style: "background:#0a2a1a;border-color:#52b788;color:#52b788;font-weight:700;text-decoration:none" }, words.buy)
    : el("span", { "data-trial-end": "buy-text", style: "font-size:12px;color:#52b788;font-weight:600;align-self:center" }, t("At padspan.traks.ca"));
  if (tabOk) buy.addEventListener("click", () => _tell(ctx, "buy"));
  const no = el("button", { class: "btn inline", "data-trial-end": "no", style: "color:#94a3b8" }, words.no);
  no.addEventListener("click", () => { _tell(ctx, "no_thanks"); _save(ctx, { trial_end_no_thanks: true }); hide(true); });
  card.appendChild(el("div", { style: "display:flex;gap:8px;flex-wrap:wrap" }, [buy, no]));
  return card;
}
