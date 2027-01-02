// Who gets told about the paid half, and what they are told.
//
// Run:  node tests/js/pro_pitch.mjs <views dir>
// Prints one JSON line: { "checks": [...], "failures": [...] }.
//
// The rule that matters most is the one that cannot be seen by reading the
// card: a PadSpan Pro customer must never be pitched PadSpan Pro.
import { pathToFileURL } from "node:url";
import { join } from "node:path";

const VIEWS_DIR = process.argv[2];
const { proPitch, BUY_URL, proPrice } =
  await import(pathToFileURL(join(VIEWS_DIR, "editions.js")).href);

const checks = [], failures = [];
const check = (name, ok, detail) => {
  checks.push(name);
  if (!ok) failures.push({ name, detail: detail === undefined ? "" : String(detail) });
};

// ── A paying customer is never sold what they already own ───────────────────
for (const st of [
  { tier: "pro", pro_has_key: true, pro_active: true },
  { tier: "pro", pro_has_key: true },
  { tier: "pro" },
  { tier: "PRO", pro_has_key: true, pro_active: true },   // case must not matter
]) {
  check(`pro tier gets no pitch (${JSON.stringify(st)})`, proPitch(st) === null, JSON.stringify(proPitch(st)));
}

// ── Bright: light placement is already theirs, so only Forensics is news ────
const bright = proPitch({ tier: "bright", pro_has_key: true, pro_active: true });
check("bright tier is pitched something", !!bright);
check("bright pitch names Forensics", /Forensics/.test(bright.text));
check("bright pitch names the 3D house and the wall screen", /3D house/.test(bright.text) && /wall screen/.test(bright.text), bright.text);
check("bright pitch does NOT sell light placement back to them",
  !/light placement/i.test(bright.text), bright.text);

// ── Free: has neither, so both are news ─────────────────────────────────────
const free = proPitch({ tier: "free" });
check("free tier is pitched something", !!free);
check("free pitch names Forensics", /Forensics/.test(free.text));
check("free pitch names light placement", /light placement/i.test(free.text));
check("free pitch names the 3D house and the wall screen", /3D house/.test(free.text) && /wall screen/.test(free.text), free.text);
check("free pitch carries the real price", free.cta.includes(proPrice()), free.cta);
check("free pitch links the purchase page", free.url === BUY_URL, free.url);

// An unknown or missing tier is treated as free — the safe side is telling
// somebody about a feature, never hiding one they paid for.
for (const st of [{}, { tier: "" }, { tier: "nonsense" }, null, undefined]) {
  const r = proPitch(st);
  check(`unknown tier falls back to the free pitch (${JSON.stringify(st)})`,
    r && r.kind === "free", r && r.kind);
}

// ── Lapsed: they PAID. Do not sell, explain, and promise nothing was lost ───
const lapsed = proPitch({ tier: "free", pro_has_key: true, pro_active: false });
check("a lapsed licence gets the lapsed message", lapsed && lapsed.kind === "lapsed", lapsed && lapsed.kind);
check("lapsed message says the work survives",
  /still here|still exportable/i.test(lapsed.text), lapsed.text);
check("lapsed message offers renewal, not a first purchase", /Renew/.test(lapsed.cta), lapsed.cta);
// Since 2026-10-28 Forensics stops recording when a licence lapses
// (forensics_store._recording_enabled); what it recorded stays searchable.
check("lapsed message says Forensics stopped recording", /Forensics has stopped recording/.test(lapsed.text), lapsed.text);
const lapsedBright = proPitch({ tier: "bright", pro_has_key: true, pro_active: false, edition: "bright" });
check("a lapsed Bright build is not told about Forensics", lapsedBright && lapsedBright.kind === "lapsed" && !/Forensics/.test(lapsedBright.text), lapsedBright && lapsedBright.text);
check("the lapsed message says history lasts its retention period", /retention period/.test(lapsed.text), lapsed.text);
check("lapsed beats tier: a lapsed pro key is not treated as pro",
  proPitch({ tier: "pro", pro_has_key: true, pro_active: false }) !== null);

// ── The free basics (freeBasics; settings.free_basics from December 1) ──────
// Before the moment every pitch is word for word what it was; from it, none
// calls placement, the plain wall or the 3D house paid, and each says what a
// key adds on top of them.
{
  const LAPSED = { tier: "free", pro_has_key: true, pro_active: false };
  const BEFORE = {
    free: "What a licence adds, in case you have never hit it: light placement, which puts every light exactly where it hangs instead of clustered in the middle of its room; the 3D house (Live Aboard); the wall screen; and Forensics, which answers which Bluetooth devices were near a scanner in any time window. ",
    bright: "Your key covers the lighting half. PadSpan Pro adds the 3D house (Live Aboard), the wall screen and Forensics — which Bluetooth devices were near a given scanner in any time window, with dwell time and CSV export. ",
    lapsed: "Your licence has lapsed, so light placement is read-only, Forensics has stopped recording (what it recorded stays searchable for its retention period), and the 3D house, the wall screen, Locate and Busy Times are off. Everything you set up is still here and comes back as you left it when you renew. ",
    lapsedBright: "Your licence has lapsed, so light placement is read-only and the 3D house and the wall screen are off. Everything you set up is still here and comes back as you left it when you renew. ",
  };
  const FROM = {
    free: "What a licence adds, in case you have never hit it: each light's shape, size and Showcase look (placing it is free); the 3D editor, Furnish and people in the 3D house; the wall screen's night dimming; rooms built from a LiDAR scan; and Forensics, which answers which Bluetooth devices were near a scanner in any time window. ",
    bright: "Your key covers the lights' looks. PadSpan Pro adds the 3D editor, Furnish and people in the 3D house, the wall screen's night dimming and burn-in protection, and Forensics — which Bluetooth devices were near a given scanner in any time window, with dwell time and CSV export. ",
    lapsed: "Your licence has lapsed, so fixture shapes, Showcase, the 3D editor, Furnish, people in 3D, the wall's night dimming, Locate and Busy Times are off, and Forensics has stopped recording (what it recorded stays searchable for its retention period). Everything you set up is still here and comes back as you left it when you renew. ",
    lapsedBright: "Your licence has lapsed, so fixture shapes, Showcase, the 3D editor, Furnish and the wall's night dimming are off; lights stay where you placed them. Everything you set up is still here and comes back as you left it when you renew. ",
  };
  const SETTINGS = { free: { tier: "free" }, bright: { tier: "bright" }, lapsed: LAPSED, lapsedBright: { ...LAPSED, edition: "bright" } };
  for (const [k, st] of Object.entries(SETTINGS)) {
    const off = proPitch(st), offFalse = proPitch({ ...st, free_basics: false }), on = proPitch({ ...st, free_basics: true });
    check(`free basics, ${k}: before the moment the words are unchanged`, off.text === BEFORE[k] && offFalse.text === BEFORE[k], off.text);
    check(`free basics, ${k}: from the moment the new words`, on.text === FROM[k] && on.kind === off.kind && on.cta === off.cta, on.text);
    check(`free basics, ${k}: from the moment nothing free is sold`,
      !/light placement|wall screen[;,]|the 3D house \(Live Aboard\)|read-only/.test(on.text), on.text);
    check(`free basics, ${k}: from the moment short enough for a card`, on.text.length < 340, on.text.length);
  }
  check("free basics: Pro is still told nothing", proPitch({ tier: "pro", free_basics: true }) === null);
}

// ── Every pitch is one short line with a link ───────────────────────────────
for (const st of [{ tier: "free" }, { tier: "bright" }, { tier: "free", pro_has_key: true, pro_active: false }]) {
  const r = proPitch(st);
  check(`pitch for ${r.kind} is short enough for a card`, r.text.length < 340, r.text.length);
  check(`pitch for ${r.kind} has a call to action`, !!r.cta && !!r.url);
}

// ── "Pro for life ends Dec 15" (lifetimeCardDue): once, while lifetime is sold ──
// Who the licence card offers lifetime to (no key, a trial, a lapsed key), until
// lifetime ends (PRO_PASS_FROM), never after it; from December 1 its words drop the $89.
{
  const E = await import(pathToFileURL(join(VIEWS_DIR, "editions.js")).href);
  const end = Date.parse(E.PRO_PASS_FROM), dec1 = Date.parse(E.PRO_LIFETIME_LAUNCH_UNTIL);
  const before = Date.parse("2026-11-24T18:00:00Z"), lastMinute = end - 60e3;
  const FREE = { tier: "free", pro_has_key: false, lifetime_card_done: false };
  const due = (s, now = before) => E.lifetimeCardDue(s, now);
  check("lifetime card: due for a free install before the end, in November and December", due(FREE) && due(FREE, dec1 + 86400e3));
  check("lifetime card: due on the last minute of December 15, Pacific", due(FREE, lastMinute) && new Date(lastMinute).toISOString() === "2026-12-16T07:59:00.000Z");
  check("lifetime card: never from the end on, or after", !due(FREE, end) && !due(FREE, end + 86400e3 * 30));
  // Pro for life on sale again for good (the owner, 2026-12-31) brings back no card that says it ends.
  const standing = Date.parse(E.PRO_LIFETIME_FROM);
  check("lifetime card: never again once lifetime is on sale for good", !due(FREE, standing) && !due(FREE, standing + 86400e3 * 60)
    && !due({ ...FREE, pro_has_key: true, license_is_trial: true, tier: "pro" }, standing));
  check("lifetime card: due for a trial and a lapsed key", due({ ...FREE, pro_has_key: true, license_is_trial: true, tier: "pro" })
    && due({ ...FREE, pro_has_key: true, pro_active: false }));
  check("lifetime card: never for a paid key that is running (Pro, Bright Pro, lifetime)",
    !due({ ...FREE, tier: "pro", pro_has_key: true, pro_active: true }) && !due({ ...FREE, tier: "bright", pro_has_key: true, pro_active: true }));
  check("lifetime card: never once shown", !due({ ...FREE, lifetime_card_done: true }));
  // An add-on key is not a year of Pro (the review, 2026-11-25): its card would say the key becomes Pro for life.
  check("lifetime card: never for a running add-on key",
    !due({ ...FREE, pro_has_key: true, addon_key: true, pro_active: true, pro_days_left: 700 })
    && !E.launchCardAnnual({ pro_has_key: true, addon_key: true, pro_active: true, pro_days_left: 700 })
    && E.launchCardAnnual({ pro_has_key: true, pro_active: true, pro_days_left: 300 }));
  check("lifetime card: shown once more where the November 30 card was seen", due({ ...FREE, launch_card_done: true }));
  const old = { ...FREE }; delete old.lifetime_card_done;
  const unloaded = { ...FREE }; delete unloaded.pro_has_key;
  check("lifetime card: never before the settings say (an older backend, or not loaded yet)", !due(old) && !due(unloaded) && !due(null));
  check("lifetime card: its words, before and from December 1", E.LIFETIME_CARD_TITLE === "Pro for life ends Dec 15"
    && E.lifetimeCardText(before) === "Pro for life is $89 until Nov 30. Then it's $168 until Dec 15, and after that there's no lifetime: Pro is $85 for two years or $49 a year. Keys already sold stay lifetime."
    && E.lifetimeCardText(dec1) === "Pro for life is $168 until Dec 15, and after that there's no lifetime: Pro is $85 for two years or $49 a year. Keys already sold stay lifetime.",
    E.lifetimeCardText(before) + " | " + E.lifetimeCardText(dec1));
  check("prices by date: lifetime $89, $168, then none; the year $45, then $49; the pass $85",
    E.proLifetimeWords(before) === "$89 CAD, once, until November 30 (then $168 until December 15)"
    && E.proLifetimeWords(dec1) === "$168 CAD (about €108 / US$117), once, until December 15" && E.proLifetimeWords(end) === ""
    && E.proLifetimeOpen(lastMinute) && !E.proLifetimeOpen(end) && !E.proPassOpen(lastMinute) && E.proPassOpen(end)
    && E.proPrice(lastMinute) === "$45 CAD/year" && E.proPrice(end) === "$49 CAD/year" && E.PRO_PASS_PRICE === "$85 CAD",
    [E.proLifetimeWords(before), E.proLifetimeWords(dec1), E.proPrice(end)].join(" | "));
  check("prices by date: lifetime $235 once for good from PRO_LIFETIME_FROM, the year and the pass unchanged",
    E.proLifetimeWords(standing) === "$235 CAD (about €152 / US$163), once" && E.proLifetimeWords(standing + 86400e3 * 365) === E.proLifetimeWords(standing)
    && E.proLifetimeWords(standing - 1) === "" && !E.proLifetimeOpen(standing - 1) && E.proLifetimeOpen(standing)
    && E.proLifetimeStanding(standing) && !E.proLifetimeStanding(standing - 1) && E.PRO_LIFETIME_PRICE === "$235 CAD"
    && E.proPrice(standing) === "$49 CAD/year" && E.proPassOpen(standing),
    [E.proLifetimeWords(standing - 1), E.proLifetimeWords(standing)].join(" | "));
  // Bright Pro and its changeover are no longer sold (the owner, 2026-12-05): no sale window or price left for them.
  check("no Bright Pro sale; the tester's two years end at the switch",
    !("brightProOpen" in E) && !("BRIGHT_PRICE" in E) && !("BRIGHT_UPGRADE_PRICE" in E)
    && E.testerTerm(lastMinute) === "two years" && E.testerTerm(end) === "one year");
  check("from the end, every pitch says $49", (() => { const r = Date.now; try { Date.now = () => end; return proPitch({ tier: "free" }).cta.includes("$49 CAD/year"); } finally { Date.now = r; } })());
}

process.stdout.write(JSON.stringify({ checks, failures }) + "\n", () => process.exit(failures.length ? 1 : 0));   // exit only once the result is written (a pipe holds 64 KiB)
