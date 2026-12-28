// PadSpan HA — BLE Room-Presence Tracking for Home Assistant
// Copyright (C) 2026 Garry Broeckling
// Licensed under the GNU General Public License v3.0
//
// Beacon Tune's Auto-Cal switch (views/calibration.js autoCalSwitch) for each kind of house's settings as the server
// sends them (with _auto_points, settings_store.auto_points_state), and for an answer from before _auto_points.
//
// Run: node tests/js/auto_cal_switch.mjs <www/padspan-ha dir> '<{kind: settings}>'
// Prints one JSON line: {kind: {label, note, press}}.
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import { install } from "./dom_shim.mjs";

install(globalThis);
const CAL = await import(pathToFileURL(join(process.argv[2], "views", "calibration.js")).href);
const kinds = { ...JSON.parse(process.argv[3]), _old: { beacon_auto_calibrate: true } };
const out = {};
for (const [kind, settings] of Object.entries(kinds)) {
  const sw = CAL.autoCalSwitch(settings);
  out[kind] = { label: sw.label, note: sw.note, press: sw.press };
}
process.stdout.write(JSON.stringify(out) + "\n", () => process.exit(0));
