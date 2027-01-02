// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
// See LICENSE file or https://www.gnu.org/licenses/gpl-3.0.html
//
// Editions and tiers, on the frontend side — a mirror of licence.py, read
// from the settings payload (settings.tier / settings.edition / tier_floor)
// and never re-derived here.
//
//   EDITION  which build was downloaded: "full" (PadSpan HA / PadSpan Pro)
//            or "bright" (PadSpan Bright / PadSpan Bright Pro).  Visibility.
//   TIER     what the key says: free < bright < pro.  Capability.
//
// Every navigable surface is classified below, once. A Bright build renders
// the `lighting` surfaces only. The map is asserted TOTAL by
// tests/test_editions_map.py: add a view to panel.js and forget to classify
// it, and the suite goes red — that is the entire mechanism by which "the
// rest just flows" without anyone remembering Bright.

// ── Where a licence comes from, and where it goes ───────────────────────────
// A gate that names a product without saying where to buy one or where to put
// the key is a dead end, and until 2026-08-24 every gate in PadSpan was one:
// the light-placement refusal said "needs PadSpan Bright Pro or PadSpan Pro"
// with no price and no link, and the ONLY key-entry field in the whole panel
// was a prompt() hidden inside the Forensics toggle — so a customer who bought
// Pro to place lights had to enable an unrelated recording feature to activate
// it. These four constants are the single source for every gate message, so a
// refusal can always answer "then what?".
export const BUY_URL = "https://padspan.traks.ca/#pro";
// Where the panel's buy links go (the owner's buy-path plan, 2026-12-05). The panel builds no PayPal link: a link that
// buys one item opens the licence server's Buy link, which sends the buyer on to PayPal at that moment's price, or says
// the item isn't on sale now (whatever this page's clock says). `r` is this key's reference (settings.license_pay_ref:
// the backend makes it from the key, licence.pay_ref; never the key), so the server prices it for this key and,
// later, pays onto it; lang=de for a German panel; from=app. A line that names several prices goes to the site's
// PadSpan Pro section instead, with the same `r` (buyUrl).
export const BUY_LINK_URL = "https://traks.ca/license/";
// The licence server's item numbers for PadSpan Pro (an add-on's is padspan-addon-<name>).
export const PRO_ITEMS = Object.freeze({ year: "padspan-pro-annual", pass: "padspan-pro-2year", lifetime: "padspan-pro-lifetime" });
function _payRef(settings) {
  const r = settings && settings.license_pay_ref;
  return typeof r === "string" && /^[0-9a-f]{20}$/.test(r) ? r : "";
}
/** The Buy link for one item (PRO_ITEMS, padspan-addon-<name>), for this install's key, in `lang` (the panel's). */
export function buyLink(settings, item, lang = "") {
  const q = new URLSearchParams({ action: "buy", item: String(item) });
  const r = _payRef(settings);
  if (r) q.set("r", r);
  if (lang === "de") q.set("lang", "de");
  q.set("from", "app");
  return `${BUY_LINK_URL}?${q.toString()}`;
}
/** The site's PadSpan Pro section (BUY_URL), with this key's reference when there is a key: for a line that names
 *  several prices. */
export function buyUrl(settings) {
  const r = _payRef(settings);
  return r ? `https://padspan.traks.ca/?r=${r}#pro` : BUY_URL;
}
/** Whether `href` is one of the buy links above carrying a key's reference: its opening is counted
 *  (addons:buy_ref_opens, the usage report's, panel.js). */
export function buyRefLink(href) {
  const h = String(href || "");
  return (h.startsWith(BUY_LINK_URL + "?action=buy&") || h.startsWith("https://padspan.traks.ca/?r=")) && /[?&]r=[0-9a-f]{20}\b/.test(h);
}
export const LIGHTS_URL = "https://padspan.traks.ca/#lights";
// Suggest an idea: GitHub Discussions → Ideas (where ideas are voted on), or
// by email for anyone without GitHub. release_notes.js has its own copy of
// IDEAS_NEW_URL (it imports nothing); tests/test_suggest_idea.py holds them equal.
export const IDEAS_URL = "https://github.com/gbroeckling/padspanHA/discussions/categories/ideas";
export const IDEAS_NEW_URL = "https://github.com/gbroeckling/padspanHA/discussions/new?category=ideas";
export const IDEAS_MAIL = "mailto:hello@traks.ca?subject=PadSpan%20idea";
// Something wrong (2026-11-21): Diagnostics' "Email support" and "Open an
// issue", the two places its report has always said to send it.
export const SUPPORT_MAIL = "mailto:hello@traks.ca?subject=PadSpan%20problem&body=What%20happened%3A%0A%0A%0AThe%20report%20from%20PadSpan%27s%20Diagnostics%20(paste%20it%20here)%3A%0A";
export const ISSUES_NEW_URL = "https://github.com/gbroeckling/padspanHA/issues/new";
// PadSpan Pro's prices, by date (the owner, 2026-11-24). Until the end of
// December 15, 2026 a year is $45 and Pro for life is on sale ($89 until
// November 30, then $168). From PRO_PASS_FROM lifetime is no longer sold, a
// year is $49, and there's a two-year pass at $85. The site and the licence
// server switch at the same moment (tests/test_site_claims.py pins them).
// PRO_PRICE is the year until then: say a price with proPrice(), never this.
export const PRO_PRICE = "$45 CAD/year";
export const PRO_PRICE_FROM_PASS = "$49 CAD/year";
export const PRO_PASS_PRICE = "$85 CAD";
export const PRO_PASS_FROM = "2026-12-16T08:00:00Z";
export function proPassOpen(now = Date.now()) { return now >= Date.parse(PRO_PASS_FROM); }
/** What a year of Pro costs now: "$45 CAD/year", or "$49 CAD/year" from PRO_PASS_FROM. */
export function proPrice(now = Date.now()) { return proPassOpen(now) ? PRO_PRICE_FROM_PASS : PRO_PRICE; }
// About what a PadSpan Pro price is in euros and US dollars (2026-12-14): many buyers are in Europe, and every price
// was said in CAD only. PayPal still charges CAD, so the CAD amount stays the price and comes first; a bracket follows
// it, in whole euros and dollars: "$99 CAD (about €64 / US$69)". Fixed rates, written only here (the site hard-codes
// the same numbers): the ECB's reference rates via Frankfurter (frankfurter.app), 2026-12-14. To update them, change
// the date and both rates together. Pro's prices only, never an add-on's.
export const ABOUT_RATES_DATE = "2026-12-14";
export const CAD_TO_EUR = 0.64487;
export const CAD_TO_USD = 0.69349;
// The bracket in each language the panel speaks, each amount where that language writes it; English for any other.
const _ABOUT = Object.freeze({
  en: (eur, usd) => `about €${eur} / US$${usd}`,
  de: (eur, usd) => `etwa ${eur} € / ${usd} US$`,
  fr: (eur, usd) => `environ ${eur} € / ${usd} $ US`,
  nl: (eur, usd) => `ongeveer € ${eur} / US$ ${usd}`,
});
/** A Pro price with about what it is in euros and US dollars after it, in `lang`: "$99 CAD" -> "$99 CAD (about €64 /
 *  US$69)", "$49 CAD/year" -> "$49 CAD/year (about €32 / US$34)", German "$49 CAD im Jahr (etwa 32 € / 34 US$)". The
 *  price itself is unchanged; anything that doesn't start "$<amount> CAD" comes back as it was. */
export function withAbout(price, lang = "en") {
  const m = /^\$(\d+(?:\.\d+)?) CAD\b/.exec(String(price));
  if (!m) return price;
  const cad = Number(m[1]), say = _ABOUT[lang] || _ABOUT.en;
  return `${price} (${say(Math.round(cad * CAD_TO_EUR), Math.round(cad * CAD_TO_USD))})`;
}
// PadSpan Bright Pro and the $12 changeover to Pro are no longer sold (the
// owner, 2026-12-05: there are no Bright customers, remove it). A Bright
// build's buy button offers PadSpan Pro, whose key unlocks light placement
// there too; a Bright Pro key already held keeps working (licence.py).
// What a new tester gets (the licence server's plan 'tester'): two years of
// Pro until PRO_PASS_FROM, one year from then (the owner, 2026-11-24).
export function testerTerm(now = Date.now()) { return proPassOpen(now) ? "one year" : "two years"; }
// PadSpan Pro for life: $89 CAD at the launch price until November 30, 2026,
// then $168 CAD until December 15, then no longer sold (2026-10-22; the end,
// the owner, 2026-11-24). The site switches its PayPal form at each moment; the
// licence server honours a payment made before each one for a week after,
// for late payment notices. Pinned to the site like the rest.
export const PRO_LIFETIME_LAUNCH_PRICE = "$89 CAD";
export const PRO_LIFETIME_FULL_PRICE = "$168 CAD";
export const PRO_LIFETIME_LAUNCH_UNTIL = "2026-12-01T08:00:00Z";
export function proLifetimeLaunch(now = Date.now()) { return now < Date.parse(PRO_LIFETIME_LAUNCH_UNTIL); }
// Boxing Day (the owner, 2026-12-03): Pro for life comes back for one day, December 26, 2026 in Pacific time
// (BOXING_DAY_FROM until BOXING_DAY_UNTIL), at PRO_LIFETIME_BOXING_PRICE, once, then never again. The same SKU as the
// lifetime sold until December 15: a key paid for with the same email becomes lifetime, keys already sold stay
// lifetime. The two-year pass, the year and the add-on sale don't change. The panel tells it ahead from PRO_PASS_FROM
// until it opens (boxingDayAhead: the licence card, the trial's end card). The one source of the window.
export const PRO_LIFETIME_BOXING_PRICE = "$99 CAD";
export const BOXING_DAY_FROM = "2026-12-26T08:00:00Z";
export const BOXING_DAY_UNTIL = "2026-12-27T08:00:00Z";
export function boxingDayOpen(now = Date.now()) {
  return now >= Date.parse(BOXING_DAY_FROM) && now < Date.parse(BOXING_DAY_UNTIL);
}
export function boxingDayAhead(now = Date.now()) { return proPassOpen(now) && now < Date.parse(BOXING_DAY_FROM); }
// Pro for life on sale again, for good (the owner, 2026-12-31): PRO_LIFETIME_PRICE once, from PRO_LIFETIME_FROM with no
// end, beside the year and the two-year pass, which don't change. The same SKU (PRO_ITEMS.lifetime) as every lifetime
// sold before: keys already sold stay lifetime, and paying with the email of a key already held makes that key
// lifetime. PRO_LIFETIME_FROM is the start of the licence server's standing window for it (tests/test_boxing_day.py
// holds it to tests/fixtures/catalogue.json, the repo's copy of the server's price list).
export const PRO_LIFETIME_PRICE = "$235 CAD";
export const PRO_LIFETIME_FROM = "2026-12-31T08:00:00Z";
export function proLifetimeStanding(now = Date.now()) { return now >= Date.parse(PRO_LIFETIME_FROM); }
/** What lifetime costs now, said one way everywhere (in English): "$89 CAD,
 *  once, until November 30 (then $168 until December 15)", "$168 CAD (about
 *  €108 / US$117), once, until December 15", "$99 CAD (about €64 / US$69),
 *  once, today only" on Boxing Day, "$235 CAD (about €152 / US$163), once" from
 *  PRO_LIFETIME_FROM, or "" while it's not sold. */
export function proLifetimeWords(now = Date.now()) {
  if (proLifetimeLaunch(now)) return PRO_LIFETIME_LAUNCH_PRICE + ", once, until November 30 (then $168 until December 15)";
  if (boxingDayOpen(now)) return withAbout(PRO_LIFETIME_BOXING_PRICE) + ", once, today only";
  if (proLifetimeStanding(now)) return withAbout(PRO_LIFETIME_PRICE) + ", once";
  return proPassOpen(now) ? "" : withAbout(PRO_LIFETIME_FULL_PRICE) + ", once, until December 15";
}
// Lifetime is on sale until PRO_PASS_FROM, again on Boxing Day, and again from PRO_LIFETIME_FROM on.
export function proLifetimeOpen(now = Date.now()) { return !proPassOpen(now) || boxingDayOpen(now) || proLifetimeStanding(now); }
// PadSpan add-ons (the owner, 2026-11-25): one feature each, for an install
// without Pro: one payment
// covers ADDON_TERM, no subscription, up to three homes, the key entered in the
// licence card. A buyer's add-ons share one key (tier "free", each add-on with
// its own end); PadSpan Pro includes them all. One entry per add-on: its name
// (licence.ADDONS, the licence server's $PSPAN_ADDONS), words, price and one
// line on what it unlocks. tests/test_site_claims.py pins every entry on sale
// to the site's #addons box and its PayPal form; settings.js says the words in
// the panel's language (ADDON_WORDS). A new add-on is a line here and there.
// on_sale_from (the owner, 2026-11-25): not sold before that moment, so
// nothing offers it until then (the licence card, the site); Pro includes it
// meanwhile, and a feature that was free and moves into it stays everyone's
// until it is (addonGate). licence.ADDON_ON_SALE_FROM says the same for the
// backend. on_sale: false with no moment: not sold until one is set
// (licence.NOT_ON_SALE; the specialty c4local until it is published).
export const ADDON_TERM = "2 years";
// December 1, 2026, 00:00 Pacific (the owner, 2026-11-25): the free basics (licence.free_basics; the panel reads the
// backend's word, settings.free_basics), the "3D house is now free" card, and maps and vacuum on sale. The backend's
// const.FREE_BASICS_FROM_TS is the same moment (tests/test_free_basics_dec1.py).
export const FREE_BASICS_FROM = "2026-12-01T08:00:00Z";
export const ADDONS_URL = "https://padspan.traks.ca/#addons";
export const ADDONS = Object.freeze([
  { name: "audio", words: "Audio", price: "$6.45 CAD", desc: "Each room's players on the map: now playing, volume, source and sound mode, tone and surround, music shared to other rooms, and Room off" },
  { name: "alarm", words: "Alarm & security", price: "$6.45 CAD", desc: "Arm and disarm, open and close garage doors and gates in their card, and test the emergency lights. A triggered alarm, locks, shades and Alert pulse stay free" },
  { name: "wifi", words: "Wi-Fi coverage", price: "$6.45 CAD", desc: "The UniFi Wi-Fi coverage map" },
  { name: "climate", words: "Climate & air quality", price: "$8.65 CAD", desc: "The ♨ Heatmap: rooms by temperature, humidity and CO₂, and each room's thermostats in its card" },
  { name: "timetravel", words: "Full house activity", price: "$7.55 CAD", desc: "The day replayed in Traceback on your Atlas map: lights, doors, sensors and who was where" },
  { name: "vacation", words: "Vacation Mode & presets", price: "$4.25 CAD", desc: "Vacation Mode and Whole house presets" },
  { name: "looks", words: "Looks pack", price: "$4.25 CAD", desc: "Four panel themes, 20 Showcase looks for the map including the West Coast Forest, and saved look presets. The light glow (Automorph) is Advanced smart lighting's" },
  // Forensics is part of Presence insights (the owner, 2026-11-26: merged): never sold on its own (on_sale: false), and
  // a key holding either has both (licence.ADDON_PART_OF; the backend's addons_licensed says so).
  { name: "forensics", words: "Forensics", price: "$5.56 CAD", on_sale: false, part_of: "insights", desc: "Which Bluetooth devices were near a receiver in any time window" },
  { name: "insights", words: "Presence insights", price: "$5.56 CAD", desc: "Locate walks you to a lost tag room by room; Busy Times shows each room's busy hours; Forensics shows which Bluetooth devices were near a receiver in any time window" },
  // maps and vacuum go on sale with the free 3D house (the December 1 free basics, FREE_BASICS_FROM).
  { name: "maps", words: "Advanced map creation", price: "$8.65 CAD", on_sale_from: FREE_BASICS_FROM,
    desc: "AI plan reading, a LiDAR scan's doors, windows, furniture and stairs in the 3D house, Furniture from scans, and floor plans from a LiDAR scan" },
  { name: "lighting", words: "Advanced smart lighting", price: "$8.65 CAD", desc: "Smart bulbs behind a wall switch work as one light that follows the day, dims for sleep and wakes you; WLED's Advanced controls; a glow from each light into its room; fixture shapes with their size and angle, the type override, Hide untouched and Showcase's Classic theme" },
  { name: "vacuum", words: "Robot vacuum", price: "$6.45 CAD", on_sale_from: FREE_BASICS_FROM,
    desc: "Your robot vacuum's map as a floor plan, the robot on the Atlas map and in 3D, room location runs, the mistake finder, and Wi-Fi while it cleans (with Wi-Fi coverage)" },
  // Energy (the owner, 2026-11-26): each room's power on the Atlas and in its card, the watts in empty rooms, standby
  // while everyone is out and who was home at spikes, from Home Assistant's own Energy setup (energy.py, views/energy.js,
  // views/energy_map.js). Not sold until the owner publishes it (on_sale: false, licence.NOT_ON_SALE), so nothing offers
  // it; PadSpan Pro includes it, and a key holding it uses it.
  { name: "energy", words: "Energy", price: "$8.65 CAD", on_sale: false,
    desc: "Each room's power on the Atlas map and in its card, the watts in rooms nobody is in, standby while you're out, and who was home at spikes" },
  // Specialty (the owner, 2026-11-25): a product of its own, sold beside the add-ons and never in their list or their
  // sale. OS 2 Local for Control4 is a separate Home Assistant integration (domain control4) PadSpan can install
  // (views/c4local.js, c4local_install.py); one payment, good for life (lifetime). on_sale: false until it is
  // published (licence.NOT_ON_SALE); on_sale_from, an ISO moment, puts it on sale by itself from then (addonOnSale).
  // The site's #c4local box shows exactly while it is on sale (tests/test_site_claims.py).
  { name: "c4local", words: "OS 2 Local for Control4", price: "$26 CAD", on_sale: false, on_sale_from: "", category: "specialty",
    lifetime: true, url: "https://padspan.traks.ca/#c4local",
    desc: "Home Assistant's Control4 integration for OS 2 controllers: a local login with the controller's system password, and room volume, mute and off" },
]);
/** Whether add-on `name` is sold at `now`: a known add-on whose on_sale_from, if any, has come; without one, an
 *  entry that is not on_sale: false. */
export function addonOnSale(name, now = Date.now()) {
  const a = ADDONS.find(x => x.name === name);
  if (!a) return false;
  return a.on_sale_from ? now >= Date.parse(a.on_sale_from) : a.on_sale !== false;
}
/** Whether add-on `name`'s features may be used: always on Pro, else the
 *  backend's own answer for the key (settings.addons_licensed, licence.addon_allowed). */
export function addonAllowed(settings, name) {
  const s = settings || {};
  if (HELD_FROM_TRIALS.includes(name) && !addonOnSale(name)) {
    // Held back from trials while not on sale: the backend's own answer decides wherever a caller has it (it leaves
    // the add-on out for a trial, puts it in for a paid Pro key); the Atlas hands only {tier, addons_licensed}.
    if (Array.isArray(s.addons_licensed)) return s.addons_licensed.includes(name);
    return currentTier(s) === "pro" && s.license_is_trial !== true;
  }
  return currentTier(s) === "pro" || (Array.isArray(s.addons_licensed) && s.addons_licensed.includes(name));
}
// Held back from a Pro trial while not on sale (the owner, 2026-11-26: "Hold it back from trials"; licence.py
// HELD_FROM_TRIALS is the backend's twin): a trial doesn't unlock it, a paid Pro key and a key holding it do. On sale,
// it follows the trial like any add-on.
export const HELD_FROM_TRIALS = Object.freeze(["energy"]);
/** The gate of a feature that was free and moves into add-on `name`: everyone's while the add-on is not on sale
 *  (nobody could buy it), then addonAllowed. licence.hass_addon_gate is its twin. Whether it is on sale is the
 *  backend's word (settings.addons_on_sale, licence.addons_on_sale, every settings read), so the panel and the
 *  backend switch on one clock, with the next poll; not said (settings not in yet) reads "not on sale". */
export function addonGate(settings, name) {
  const s = settings || {};
  return !(Array.isArray(s.addons_on_sale) && s.addons_on_sale.includes(name)) || addonAllowed(s, name);
}
/** The robot vacuum's features (the Robot vacuum add-on): addonGate, and a Bright key, which has had them all along
 *  (never demoted). vacuum_import.licensed is its twin. */
export function vacuumAllowed(settings) {
  return addonGate(settings, "vacuum") || tierAtLeast(currentTier(settings), "bright");
}
// Black Friday (the owner, 2026-11-25): every add-on on sale at HALF its price, rounded down to the cent, from
// ADDON_HALF_FROM (Friday November 27, 2026, 00:00 Pacific) until ADDON_HALF_UNTIL (the end of January 1, 2027,
// Pacific). Every price an add-on is quoted at comes from addonPrice / addonPriceParts, so the panel switches by
// itself at the two moments; the site's #addons forms switch at the same two (tests/test_site_claims.py pins them),
// and the licence server takes the half price by the payment's date.
export const ADDON_HALF_FROM = "2026-11-27T08:00:00Z";
export const ADDON_HALF_UNTIL = "2027-01-02T08:00:00Z";
export function addonHalfOff(now = Date.now()) {
  return now >= Date.parse(ADDON_HALF_FROM) && now < Date.parse(ADDON_HALF_UNTIL);
}
/** Half of a price ("$6.45 CAD"), rounded down to the cent: "$3.22 CAD". */
export function halfPrice(price) {
  const cents = Math.round(Number(String(price).replace(/[^\d.]/g, "")) * 100);
  return `$${(Math.floor(cents / 2) / 100).toFixed(2)} CAD`;
}
/** What add-on `name` costs at `now`: { price ("$3.22 CAD" in the sale, else "$6.45 CAD"), normal ("$6.45"), half
 *  (true in the sale) }, or null for no such add-on. One that isn't on sale yet, or a specialty, is never half off. */
export function addonPriceParts(name, now = Date.now()) {
  const a = ADDONS.find(x => x.name === name);
  if (!a) return null;
  const half = addonHalfOff(now) && addonOnSale(name, now) && a.category !== "specialty";   // a specialty is never in a sale
  return { price: half ? halfPrice(a.price) : a.price, normal: a.price.replace(/ CAD$/, ""), half };
}
/** An add-on's price now, as the site sells it ("$8.65 CAD"; "$4.32 CAD" in the sale), "" for no such add-on: what a
 *  refusal says beside the add-on's name ("PadSpan Pro or the Climate & air quality add-on ($8.65 CAD)"), never written out
 *  there. */
export function addonPrice(name, now = Date.now()) {
  const p = addonPriceParts(name, now);
  return p ? p.price : "";
}
/** The price in full, in English: "$3.22 CAD — Black Friday price until January 1 (then $6.45)" in the sale (the
 *  owner's words, 2026-11-27, as the site says it), the price otherwise. settings.js says the same in the panel's
 *  language (addonPriceSaid). */
export function addonPriceWords(name, now = Date.now()) {
  const p = addonPriceParts(name, now);
  if (!p) return "";
  return p.half ? `${p.price} — Black Friday price until January 1 (then ${p.normal})` : p.price;
}
// Cross discount (the owner, 2026-11-25): an install that holds Advanced map creation pays 30% off Robot vacuum,
// and one that holds Robot vacuum pays 30% off Advanced map creation, rounded down to the cent ($8.65 -> $6.05,
// $6.45 -> $4.51). The better of that and the Black Friday half price, never both. The site can't know who holds
// what, so it says the rule in words and charges the public price; the discounted purchase is the licence card's own
// link (addonBuyUrl, the licence server's Buy link with this key's reference), and the licence server takes the lower
// amount only while the key holds the other add-on running.
export const ADDON_CROSS = Object.freeze({ maps: "vacuum", vacuum: "maps" });
export const ADDON_CROSS_PERCENT = 30;
const _cents = (price) => Math.round(Number(String(price).replace(/[^\d.]/g, "")) * 100);
/** A price ("$6.45 CAD") less ADDON_CROSS_PERCENT, rounded down to the cent: "$4.51 CAD". */
export function crossPrice(price) {
  return `$${(Math.floor(_cents(price) * (100 - ADDON_CROSS_PERCENT) / 100) / 100).toFixed(2)} CAD`;
}
/** What add-on `name` costs THIS install at `now`: addonPriceParts, plus cross (true when the 30% is the better
 *  price, `with` the add-on held), once `name` is on sale. The other add-on counts only while it runs, not in the days
 *  of grace after its end (settings.addons_running, licence.addons_running), as the licence server charges the pair
 *  price only then; on Pro, none: Pro includes them all and buys none. null for no such add-on. The licence card's one
 *  price. */
export function addonPriceFor(settings, name, now = Date.now()) {
  const p = addonPriceParts(name, now);
  if (!p) return null;
  const s = settings || {};
  const other = ADDON_CROSS[name];
  const held = !!other && addonOnSale(name, now) && currentTier(s) !== "pro" && Array.isArray(s.addons_running)
    && s.addons_running.includes(other);
  const cross = held ? crossPrice(ADDONS.find(x => x.name === name).price) : "";
  if (!cross || _cents(cross) >= _cents(p.price)) return { ...p, cross: false };
  return { price: cross, normal: p.normal, half: false, cross: true, with: other };
}
/** Where the licence card's link for add-on `name` goes: the licence server's Buy link for padspan-addon-<name>, with
 *  this key's reference, which charges this key's price (the pair price included). */
export function addonBuyUrl(settings, name, lang = "") {
  return buyLink(settings, `padspan-addon-${name}`, lang);
}
/** Whether this install's key is an add-on key (not a Pro key), lapsed or
 *  not: the backend's own answer (settings.addon_key, licence.is_addon_key).
 *  pro_has_key stays "a licence key is on this install". */
export function addonKey(settings) {
  return !!settings && settings.addon_key === true;
}
// "Half off every add-on through January 1", the one Overview card about the
// sale (panel.js _addonSaleCard; the owner, 2026-11-25), held to the lifetime
// card's discipline: once, to an administrator, never on a wall, only while
// addonHalfOff, and only once the backend says it was never shown
// (addon_sale_card_done: a key an older backend does not send reads as "not
// known", never as "due"). Due to an install without paid Pro: no key, a
// trial, a lapsed key, Bright, or an add-on key that lacks an add-on on sale.
// A running Pro key (bought or given) includes every add-on, so never there.
// Nor on a home the licence server refused though the key is valid (HOME_STOPS).
export function addonSaleCardDue(settings, now = Date.now()) {
  const s = settings || {};
  if (!addonHalfOff(now) || !("addon_sale_card_done" in s) || s.addon_sale_card_done) return false;
  if (typeof s.pro_has_key !== "boolean") return false;            // not loaded yet: no flash
  if (s.pro_has_key && HOME_STOPS.includes(s.license_home_status)) return false;   // the key is valid; only this home was refused
  if (!addonSaleCardPicks(s, now).length) return false;            // it names what it offers: never an empty list
  if (s.license_is_trial && s.pro_active !== false) return true;
  return ADDONS.some(a => addonOnSale(a.name, now) && a.category !== "specialty" && !addonAllowed(s, a.name));   // never in the sale
}
// The few the card names with their half price: the first three on sale this
// install can't use yet, in this order.
const SALE_CARD_PICKS = ["audio", "lighting", "climate", "timetravel", "looks", "alarm", "insights", "vacation", "wifi"];
export function addonSaleCardPicks(settings, now = Date.now()) {
  const s = settings || {};
  const trial = !!s.license_is_trial;
  return SALE_CARD_PICKS.filter(n => addonOnSale(n, now) && (trial || !addonAllowed(s, n))).slice(0, 3);
}
// An add-on offered where it is refused or sold (the usage report, only when it
// is on: the send is the panel's _telemetryEvent): once per page load per
// place, because the views draw again every few seconds. telemetry.py
// ADDON_OFFER_PLACES lists the places; a click is counted each time.
const _offersSeen = new Set();
export function addonOfferSeen(send, place, name) {
  const k = place + ":" + name;
  if (typeof send !== "function" || _offersSeen.has(k)) return;
  _offersSeen.add(k);
  try { send("addon_offer:" + k); } catch (_) { /* the report is a courtesy */ }
}
// A feature tip's feature used (views/tips.js noteUse), said to the page as an event so a view need import nothing
// more: Locate, Busy Times, WLED's Advanced tab. Only on the house's own data (live), never the sample house's.
// Nothing is sent anywhere; the panel or the Atlas page writes it down with the tips' state.
export function tipUsed(id, live = true) {
  if (!live) return;
  try {
    if (typeof globalThis.dispatchEvent === "function" && typeof CustomEvent === "function")
      globalThis.dispatchEvent(new CustomEvent("padspan-tip-used", { detail: String(id) }));
  } catch (_) { /* a tip is never the error */ }
}
export function addonUsedSeen(send, name) {
  const k = "used:" + name;
  if (typeof send !== "function" || _offersSeen.has(k)) return;
  _offersSeen.add(k);
  try { send("addon_used:" + name); } catch (_) { /* the report is a courtesy */ }
}
// "Pro for life ends Dec 15", the one Overview card about it (panel.js
// _launchPriceCard; the owner, 2026-11-24). It took the place of the launch
// price's card, with its own flag, so an administrator who saw that one sees
// this once more. Shown once, to an administrator, while lifetime is on sale
// (proLifetimeOpen); from December 1 its words drop the $89. Due where the
// licence card offers lifetime too (no key, a trial, a lapsed key) and to a
// running key for a year (Pro or Bright Pro): paid with the same email, the
// licence server makes that key lifetime (issue_lifetime). A lifetime key
// runs to 2099, so "under ten years left" is a year's key. Only once the
// backend says it was never shown (lifetime_card_done: a key an older backend
// does not send reads as "not known", never as "due").
export const LIFETIME_CARD_TITLE = "Pro for life ends Dec 15";
export function lifetimeCardText(now = Date.now()) {
  return (proLifetimeLaunch(now)
      ? "Pro for life is $89 until Nov 30. Then it's $168 until Dec 15, and after that"
      : "Pro for life is $168 until Dec 15, and after that")
    + " there's no lifetime: Pro is $85 for two years or $49 a year. Keys already sold stay lifetime.";
}
export function launchCardAnnual(settings) {
  const s = settings || {};
  return s.pro_has_key === true && s.pro_active === true && !s.license_is_trial && !addonKey(s)
    && typeof s.pro_days_left === "number" && s.pro_days_left < 3650;
}
// Its own window, until PRO_PASS_FROM: proLifetimeOpen is true again on Boxing Day, which has its own card, and from
// PRO_LIFETIME_FROM on, which has none (its words would say lifetime ends).
export function lifetimeCardDue(settings, now = Date.now()) {
  const s = settings || {};
  if (proPassOpen(now) || !("lifetime_card_done" in s) || s.lifetime_card_done) return false;
  if (typeof s.pro_has_key !== "boolean") return false;            // not loaded yet: no flash
  if (s.pro_has_key && HOME_STOPS.includes(s.license_home_status)) return false;   // the key is valid; only this home was refused
  return !s.pro_has_key || s.pro_active === false || !!s.license_is_trial || launchCardAnnual(s);
}
// The Boxing Day card (the owner, 2026-12-03), the same card on its own day (panel.js _launchPriceCard): once, to an
// administrator, never on a wall, only while boxingDayOpen, with its own flag (boxing_day_card_done: an install that
// saw the December 15 card sees this once too; a key an older backend does not send reads as "not known", never as
// "due"). Only to a house without a running paid licence: no key, a trial or a lapsed key. English in every language,
// as the December 15 card is.
export const BOXING_DAY_CARD_TITLE = "Boxing Day: Pro for life " + PRO_LIFETIME_BOXING_PRICE.replace(/ CAD$/, "");
export function boxingDayCardText() {
  return "Today only: PadSpan Pro for life, " + withAbout(PRO_LIFETIME_BOXING_PRICE) + ", once. It ends at the end of December 26"
    + " (Pacific time). After that, Pro is $85 for two years or $49 a year. Keys already sold stay lifetime.";
}
export function boxingDayCardDue(settings, now = Date.now()) {
  const s = settings || {};
  if (!boxingDayOpen(now) || !("boxing_day_card_done" in s) || s.boxing_day_card_done) return false;
  if (typeof s.pro_has_key !== "boolean") return false;            // not loaded yet: no flash
  if (s.pro_has_key && HOME_STOPS.includes(s.license_home_status)) return false;   // the key is valid; only this home was refused
  return !s.pro_has_key || s.pro_active === false || !!s.license_is_trial;
}
// "The 3D house is now free", the one Overview card about the free basics
// (panel.js _freeHouseCard; the owner, 2026-11-25): once, to an administrator,
// never on a wall, from the moment the backend says the basics are free
// (settings.free_basics, licence.free_basics: December 1), to an install
// without Pro (Pro had it all along). Its own flag (house3d_free_card_done),
// saved the moment it first shows; a key an older backend does not send reads
// as "not known", never as "due".
export function freeHouseCardDue(settings) {
  const s = settings || {};
  if (!freeBasics(s) || !("house3d_free_card_done" in s) || s.house3d_free_card_done) return false;
  return currentTier(s) !== "pro";
}
// Where "what changed" lives. The same page the update-check manifest
// points at (release.py sets notes_url to it), so the notification and the
// in-panel card cannot disagree about where the release notes are. ?hl=en
// because the notes are English only: without it, a visitor from Germany,
// Austria or Switzerland lands on the German page (site/.htaccess) instead.
export const WHATSNEW_URL = "https://padspan.traks.ca/?hl=en#whatsnew";

// ── What to say about the paid half, to whom ────────────────────────────────
// Most free installs have never seen the paid features — the only place they
// are named is a refusal you hit by trying to use them. The what's-new card
// is a fair place to say what they are: once per release, one line, no badge
// and no banner.
//
// What it says depends on what the licence already covers, because pitching
// somebody a thing they have already bought is an insult:
//
//   pro     -> null. They have it all. Say nothing.
//   bright  -> what Pro adds: the 3D house, the wall screen and Forensics;
//              light placement is already theirs.
//   free    -> the main paid features, light placement first.
//   lapsed  -> what stopped (Forensics stops recording; what it recorded
//              stays searchable), and that nothing was lost.
//
// An add-on key is not a Pro licence: it is pitched as free, lapsed or not.
// From the free basics (freeBasics: placement, the plain wall and the 3D house
// free), each names only what a key adds on top of them.
//
// What stops when a Pro key lapses, from the free basics on (freeBasics: placing
// lights, the plain wall screen and the 3D house stay free), in the order it is
// said. The one list: proPitch's lapsed text below and the trial's end card
// (views/trial_end.js, which says each in the panel's language by its id) read
// it. `bright`: a Bright build shows it too (it has no Forensics, Locate, Busy
// Times or people in 3D).
export const PRO_LAPSE_LIST = Object.freeze([
  { id: "fixture_shapes", words: "fixture shapes", bright: true },
  { id: "showcase", words: "Showcase", bright: true },
  { id: "editor_3d", words: "the 3D editor", bright: true },
  { id: "furnish", words: "Furnish", bright: true },
  { id: "people_3d", words: "people in 3D" },
  { id: "wall_dim", words: "the wall's night dimming", bright: true },
  { id: "locate", words: "Locate" },
  { id: "busy_times", words: "Busy Times" },
  { id: "forensics", words: "Forensics recording" },
]);
/** PRO_LAPSE_LIST as this build shows it. */
export function proLapseList(settings) {
  const bright = currentEdition(settings) === "bright";
  return PRO_LAPSE_LIST.filter(i => !bright || i.bright);
}
// "a, b and c"
function _andList(words) {
  return words.length < 2 ? words.join("") : words.slice(0, -1).join(", ") + " and " + words[words.length - 1];
}
// A home the key doesn't count (a copy of a home: licence.COPY_REFUSALS, the licence server's license_home_status).
// After its 14 days a PadSpan Pro key's home there says the owner's sentence (2026-12-05) in place of "expired":
// proPitch below (kind copy_home) and the licence and Forensics cards (settings.js LICENCE_LINES.stopped).
export const COPY_REFUSED = Object.freeze(["needs_report", "activation_rate"]);
// Every status where the key is still valid but it stops on this home: a copy of a home, a home past the first two
// with a usage report off on the key (needs_all_reports), and the licence server's other refusals of a home (the key
// is on all its homes, is paused for new ones, or this home was removed from it). The cards and the banner say each
// one the same way, and none is offered a renewal: renewing brings nothing back here (final review, 2026-12-06).
export const HOME_STOPS = Object.freeze([...COPY_REFUSED, "needs_all_reports", "activation_limit", "homes_frozen", "removed"]);
// Pure on purpose: it takes the settings payload and returns text, so the rule
// can be tested without a browser (tests/js/pro_pitch.mjs).
export function proPitch(settings) {
  const st = settings || {};
  const tier = String(st.tier || "free").toLowerCase();
  const hasKey = !!st.pro_has_key && !addonKey(st);
  const lapsed = st.pro_active === false;
  const fb = freeBasics(st);

  // The key is still valid, so no Renew: renewing brings nothing back here. Under the reports rule, the one thing to do
  // (`open`: the usage report's card, focus.js openUsageReport), where this home's report is what is off; for the
  // month, or a report off on another home, nothing. panel.js says it in the panel's language (the English here is its
  // source: tests/js/whats_new_card.mjs holds the two equal).
  if (hasKey && lapsed && String(st.license_tier || "").toLowerCase() !== "bright" && HOME_STOPS.includes(st.license_home_status)) {
    const reports = st.license_home_status === "needs_report"
      || (st.license_home_status === "needs_all_reports" && st.telemetry_enabled === false);
    return { kind: "copy_home", text: "PadSpan Pro has stopped on this home. Your key is still valid. ",
             cta: reports ? "Turn on Help improve PadSpan" : null, open: reports ? "usage_report" : null };
  }
  if (hasKey && lapsed) {
    // A Bright build shows no Forensics, Locate or Busy Times: name only what it shows (proLapseList).
    const items = proLapseList(st);
    const words = items.filter(i => i.id !== "forensics").map(i => i.words);
    const off = fb
      ? (currentEdition(st) === "bright"
        ? _andList(words) + " are off; lights stay where you placed them. "
        : _andList(words) + " are off"
          + (items.some(i => i.id === "forensics")
            ? ", and Forensics has stopped recording (what it recorded stays searchable for its retention period). " : ". "))
      : currentEdition(st) === "bright"
      ? "light placement is read-only and the 3D house and the wall screen are off. "
      : "light placement is read-only, Forensics has stopped recording (what it recorded stays searchable "
        + "for its retention period), and the 3D house, the wall screen, Locate and Busy Times are off. ";
    return {
      kind: "lapsed",
      text: "Your licence has lapsed, so " + off
          + "Everything you set up is still here and comes back as you left it when you renew. ",
      cta: `Renew PadSpan Pro — ${withAbout(proPrice())}`,
      url: buyUrl(st),
    };
  }
  if (tier === "pro") return null;
  if (tier === "bright") {
    return {
      kind: "bright",
      text: fb
        ? "Your key covers the lights' looks. PadSpan Pro adds the 3D editor, Furnish and people in the 3D house, "
          + "the wall screen's night dimming and burn-in protection, and Forensics — which Bluetooth devices were "
          + "near a given scanner in any time window, with dwell time and CSV export. "
        : "Your key covers the lighting half. PadSpan Pro adds the 3D house (Live Aboard), the wall "
          + "screen and Forensics — which Bluetooth devices were near a given scanner in any time window, "
          + "with dwell time and CSV export. ",
      cta: `PadSpan Pro — ${withAbout(proPrice())}`,
      url: buyUrl(st),
    };
  }
  return {
    kind: "free",
    text: fb
      ? "What a licence adds, in case you have never hit it: each light's shape, size and Showcase look "
        + "(placing it is free); the 3D editor, Furnish and people in the 3D house; the wall screen's night "
        + "dimming; rooms built from a LiDAR scan; and Forensics, which answers which Bluetooth devices were near "
        + "a scanner in any time window. "
      : "What a licence adds, in case you have never hit it: light placement, which puts every "
        + "light exactly where it hangs instead of clustered in the middle of its room; the 3D house "
        + "(Live Aboard); the wall screen; and Forensics, which answers which Bluetooth devices were "
        + "near a scanner in any time window. ",
    cta: `PadSpan Pro — ${withAbout(proPrice())}`,
    url: buyUrl(st),
  };
}
// The one true path to the licence card. If this moves, it moves here.
export const LICENCE_PATH = "Settings \u2192 Features \u2192 PadSpan licence";

export const TIERS = ["free", "bright", "pro"];

export function tierAtLeast(tier, want) {
  const r = t => { const i = TIERS.indexOf(String(t || "").toLowerCase()); return i < 0 ? 0 : i; };
  return r(tier) >= r(want);
}

/** The effective tier the backend computed, off the settings payload. */
export function currentTier(settings) {
  const t = String((settings && settings.tier) || "").toLowerCase();
  return TIERS.includes(t) ? t : "free";
}

// ── The Atlas's layout (2026-12-25) ─────────────────────────────────────────
// One choice with three values wherever it is offered (Settings → Atlas, Mapping → Atlas builder; review D-7: Mapping's
// "▦ Classic layout" left the house regrouped): classic (the bars above the map), rail (the icon rail: atlas_layout_v2)
// and homes (the regrouped Atlas: atlas_layout_homes, off for every house). Offered on Pro, the rail layout's tier
// (below Pro, off a wall, every screen is classic whatever is chosen).
export const ATLAS_LAYOUTS = Object.freeze(["classic", "rail", "homes"]);
/** The house's layout, from its two keys by one rule: homes only while the rail layout's own switch is on (so an older
 *  version, which reads atlas_layout_v2 alone, shows the rail layout). */
export function atlasLayoutOf(s) { return s && s.atlas_layout_v2 ? (s.atlas_layout_homes === true ? "homes" : "rail") : "classic"; }
/** What choosing one saves: both keys, always, so the house then really has that one. */
export function atlasLayoutSave(want) { return { atlas_layout_v2: want !== "classic", atlas_layout_homes: want === "homes" }; }
/** Whether the choice is offered: Pro, as the rail layout (lights_panel.js _layoutInUse). */
export function atlasLayoutOffered(settings) { return currentTier(settings) === "pro"; }

// ── Features that move down the ladder (licence.py FREE_BASICS) ─────────────
// Exact placement of lights and devices, the plain wall mode and the 3D
// house's basics move to the free tier together. The backend sends
// settings.free_basics only while its switch is on; absent, each rung below is
// where it always was. Each takes the settings payload, or a host's boolean
// (host.freeBasics) where a view has no settings to hand.
export function freeBasics(s) { return s === true || (!!s && typeof s === "object" && s.free_basics === true); }
export function placementTier(s) { return freeBasics(s) ? "free" : "bright"; }
export function wallTier(s) { return freeBasics(s) ? "free" : "pro"; }
export function house3dTier(s) { return freeBasics(s) ? "free" : "pro"; }

export function currentEdition(settings) {
  return String((settings && settings.edition) || "").toLowerCase() === "bright" ? "bright" : "full";
}

// The classification. `lighting` is what PadSpan Bright is; `presence` is
// everything the lighting product does not show. Health and Settings are
// lighting because a Bright install still has to be diagnosed and configured
// — both trim themselves by edition inside, as Rooms does (no receivers or
// people in Bright: views/rooms.js).
export const SURFACE_CLASS = Object.freeze({
  overview:    "presence",
  purelive:    "presence",
  follow:      "presence",
  objects:     "presence",
  devices:     "presence",
  bluetooth:   "presence",
  presence:    "presence",
  history:     "presence",
  monitor:     "presence",
  maps:        "lighting",
  rooms:       "lighting",      // the Rooms page (2026-10-30); in Bright it trims itself to the lighting fields
  events:      "presence",
  health:      "lighting",
  settings:    "lighting",
  manage:      "presence",
  debug:       "presence",
  diagnostics: "presence",
  qa:          "presence",
  training:    "presence",
  calibration: "presence",
  receivers:   "presence",    // Bluetooth receivers: the presence build's
  traceback:   "presence",
  forensics:   "presence",
  sandbox:     "presence",
  occupancy:   "presence",
  guests:      "presence",      // guest tags (0.38.178): a tag lent to a guest is presence
  setup:       "presence",      // the guided Setup: receivers and calibration are presence
  ai_wizard:   "presence",      // Let Claude draw your rooms: rooms for presence (never offered in Bright)
  // The developer's install-base dashboard is about BOTH builds' installs,
  // but it is a presence-build surface: Bright has no Pro key to present.
  installbase: "presence",
  wifi: "presence",           // Wi-Fi coverage: needs the presence side's tracked phones and its floor model
  energy: "presence",         // Energy (the add-on): empty rooms and who was home come from the presence side
});

/**
 * Which of `ids` a build shows. The full edition shows everything it is
 * handed. Bright shows the lighting surfaces — and the presence ones too when
 * the reveal switch is on (settings.bright_reveal_presence): hide-by-default,
 * never hidden for good.
 */
export function surfacesForEdition(ids, settings) {
  const edition = currentEdition(settings);
  if (edition !== "bright") return ids.slice();
  const reveal = !!(settings && settings.bright_reveal_presence);
  return ids.filter(id => reveal || SURFACE_CLASS[id] === "lighting");
}
