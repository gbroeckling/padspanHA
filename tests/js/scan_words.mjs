// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// What the plan correction from a room scan says, in the page's language (views/scan_words.js), RUN with the shipped
// language files served from disk: an English page shows the server's own English; a German, French or Dutch page the
// sentence by its id with its values (a number written the language's way, a plan with no name worded); an answer
// without an id (an older server) or with one this page doesn't know (a newer server) the English it came with; nothing
// said, the fallback.
//
// usage: scan_words.mjs <www/padspan-ha dir>
// prints one JSON line: { cases: {name: ok}, failures: [...] }

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const WWW = process.argv[2];
if (!WWW) { console.error("usage: scan_words.mjs <www/padspan-ha dir>"); process.exit(2); }

const failures = [], cases = {};
const check = (name, ok, detail) => { if (cases[name] !== false) cases[name] = !!ok; if (!ok) failures.push({ name, detail: detail === undefined ? null : detail }); };

globalThis.fetch = async (url) => {
  const key = new URL(String(url)).pathname.split("/i18n/")[1];
  try { return { ok: true, json: async () => JSON.parse(readFileSync(join(WWW, "i18n", key), "utf-8")) }; }
  catch (_) { return { ok: false, json: async () => ({}) }; }
};

const I = await import(pathToFileURL(join(WWW, "views", "i18n.js")).href);
const W = await import(pathToFileURL(join(WWW, "views", "scan_words.js")).href);
const lang = (l) => I.useLanguage({ language: l }, ["lineup2"]);

// As scan_correct.py answers (Refused.answer, a preview's warning), and as an older server did.
const ALREADY = { ok: false, code: "already", why: "already_size", args: {},
  message: "This plan already has the size this scan says, so there is nothing to correct." };
const GAP = { ok: false, code: "no_outline", why: "outline_gap", args: { gap_m: 2, passage_m: 1.5 },
  message: "PadSpan couldn't close this scan's outline: its walls leave a gap 2.0 m wide, wider than a doorway (1.5 m at most), so where the room ends isn't known. Line it up by hand instead: lay it over the plan, or tap the same points on both." };
const NAMELESS = { ok: false, code: "no_room", why: "picked_room_not_traced", args: { room: "Küche", plan: { word: "this_plan" } },
  message: "Küche, the room picked for this scan, isn't traced on this plan, so the plan can't be checked from it. Trace the room on the plan (Mapping, Edit, Rooms) and check again, or line the scan up by hand." };
const OLD = { ok: false, code: "already", message: "This plan already has the size this scan says, so there is nothing to correct." };
const NEWER = { ok: false, code: "later", why: "a_sentence_from_a_later_version", args: { n: 3 }, message: "A sentence from a later version." };

await lang("en");
check("english", W.said(GAP) === GAP.message && W.said(NAMELESS) === NAMELESS.message && W.said(OLD) === OLD.message,
  { gap: W.said(GAP), nameless: W.said(NAMELESS) });

check("german", (await lang("de")) === "de"
  && W.said(ALREADY) === "Dieser Grundriss hat schon die Größe, die dieser Scan angibt, also gibt es nichts zu korrigieren.", W.said(ALREADY));
const gap = W.said(GAP);
check("german_values", gap.startsWith("PadSpan konnte den Umriss dieses Scans nicht schließen: Seine Wände lassen eine 2,0 m breite Lücke")
  && gap.includes("(höchstens 1,5 m)"), gap);
check("german_nameless", W.said(NAMELESS).startsWith("Küche, der für diesen Scan gewählte Raum, ist auf diesem Grundriss nicht nachgezeichnet"),
  W.said(NAMELESS));
check("older_server", W.said(OLD) === OLD.message, W.said(OLD));
check("newer_server", W.said(NEWER) === NEWER.message, W.said(NEWER));
check("nothing_said", W.said(null) === "Es wurde nichts geändert." && W.said({ ok: false }, "") === ""
  && W.said({ ok: false }, "Welcher Raum?") === "Welcher Raum?", [W.said(null), W.said({ ok: false }, "")]);

check("french", (await lang("fr")) === "fr" && W.said(GAP).includes("un espace de 2,0 m") && W.said(NAMELESS).includes("sur ce plan"),
  [W.said(GAP), W.said(NAMELESS)]);
check("dutch", (await lang("nl")) === "nl" && W.said(GAP).includes("een opening van 2,0 m breed") && W.said(NAMELESS).includes("op deze plattegrond"),
  [W.said(GAP), W.said(NAMELESS)]);

console.log(JSON.stringify({ cases, failures }));
