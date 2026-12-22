# NOTES: feat/compass-card (work in progress; delete this file before the branch is merged)

## Ask 1: hold the compass for "Where your house is" (done, WIP-pushed)
- views/live_aboard_where.js (new): the card. live_aboard.js: hold (HOLD_MS from lights_map.js, on release,
  ring via CSS), Shift+Enter / ContextMenu / Shift+F10 key, openWhere/closeWhere, hookNorth shared with the pill,
  previewNorth/putNorthBack, saveNorth returns a Promise<boolean>. One save path: the card's Save is saveNorth.
- fabric_compass.js: azimuthOf, compassPoint. live_aboard_house.js + telemetry.py: house3d_compass:<word>
  (opened, north_saved, copied, go_ha, go_bridge); installbase.js labels; server/telemetry_summary.py section.
- live_aboard_show.js GO_TO.gps_bridge; settings.js: GPS Bridge card data-focus-part, ?part= opens its folded section.
- lights_panel.js: sidebar hands fabric_origin_lat/lon to the view.
- i18n: aboard group (+ live_aboard_where.js in scripts/i18n_coverage.py), de/fr/nl; help line in all 3.
- Manual: docs/manual/16-live-aboard.md (+de), site pages rebuilt. changelog.d/compass-card.md.
- Tests: tests/js/live_aboard_compass.mjs + tests/test_live_aboard_compass.py (17 cases pass);
  test_live_aboard_house/use (event sets), test_settings_sections (+mjs) pass.
- Browser check: real Atlas sidebar over a fake HA (temp page in %TEMP%/claude/compasscard): tap, hold, +10, Save
  -> settings_set {fabric_bearing_deg}, Escape all work. One unexplained 404 in the console (to identify).

## Ask 2: remember the 3D view across browser restarts (to do)
- Owner: "when the atlas house is rotated, that rotation is lost everytime the browser is restarted".
- Plan: save cam (theta, phi, radius, target; per floor if floorCams is) to localStorage per house/screen when
  cam.moved, throttled; restore on load instead of the fit; fall back to the fit when the target is off the house;
  never fight edgecut / wall rotate / walk / north-up / saved-view flights. Tests, changelog line, manual line.

## Left
- Ask 2; screenshots desktop + phone; push; GitHub CI green; delete this file.
