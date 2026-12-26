// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// What every fake Home Assistant answers to padspan_ha/follow_alert_get, run: the sample house through its own
// route() (Sample mode and the public demo's estate), and each other fake's own answer, its `case` taken from its file
// and run with each house it can have (the estate's sample house, or none: the classic house).
//
// usage: demo_alerts_answer.mjs <repo root> <file with a case for follow_alert_get, relative to the root>...
// prints one JSON line: { "<file>": [answer, ...] | {error}, "sample_house.js route": answer }

import { pathToFileURL } from "node:url";
import { join } from "node:path";
import { readFileSync } from "node:fs";

const ROOT = process.argv[2];
const WWW = join(ROOT, "custom_components", "padspan_ha", "www", "padspan-ha");
const CMD = "padspan_ha/follow_alert_get";
const { createSampleHouse } = await import(pathToFileURL(join(WWW, "sample_house.js")).href);
const house = createSampleHouse();
const m = { id: 1, type: CMD };
const out = { "sample_house.js route": house.route(m) ?? null };

/** The statement after `case "<CMD>":`, to its `;` outside any bracket. */
function caseBody(src) {
  const label = `case "${CMD}":`;
  const at = src.indexOf(label);
  if (at < 0) return null;
  let i = at + label.length, depth = 0, quote = null;
  for (; i < src.length; i++) {
    const c = src[i];
    if (quote) { if (c === "\\") i++; else if (c === quote) quote = null; continue; }
    if (c === '"' || c === "'" || c === "`") quote = c;
    else if ("([{".includes(c)) depth++;
    else if (")]}".includes(c)) depth--;
    else if (c === ";" && depth === 0) break;
  }
  return src.slice(at + label.length, i + 1).trim();
}

for (const file of process.argv.slice(3)) {
  try {
    const body = caseBody(readFileSync(join(ROOT, file), "utf-8"));
    if (!body) { out[file] = { error: "no case for " + CMD }; continue; }
    const clone = (v) => JSON.parse(JSON.stringify(v));
    const run = new Function("finished", "m", "clone", body);
    out[file] = [house, null].map((finished) => run(finished, m, clone) ?? null);
  } catch (e) {
    out[file] = { error: String(e) };
  }
}
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
