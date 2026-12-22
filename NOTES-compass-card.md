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

## Ask 2: remember the 3D view across browser restarts (done, pushed)
- Owner: "when the atlas house is rotated, that rotation is lost everytime the browser is restarted" and
  "Same issue on the 3d view". Only one 3D house exists: live_aboard.js, mounted as slot "atlas" (sidebar Atlas,
  full screen, wall kiosk) and "builder" (Mapping). Fixed once there, keyed by slot (prefs -> localStorage
  padspan_la3d_cam_<slot>), per floor: "the view kept" section (PREF_CAM, ownCam, writeCam, keptCam, keptTurn).
- Only a hand's move is kept (orbitBy/panBy/zoomAt, preset byHand, the two north-up paths); never walking/flying.
  Throttled 1 s, written at lift, page hidden, detach, release.
- openView: kept view for the floor (not with Edgecut), else fit at the kept turn. Sidebar: panel.open() home;
  homeGoal (default home and idle return) uses keptTurn(); a home set by hand wins. followFloor falls back to keptCam.
- Tests: tests/js/live_aboard_kept_view.mjs + tests/test_live_aboard_kept_view.py (7 cases; they fail on the old code).
- Changelog + manual (16-live-aboard.md + de) lines added, site pages rebuilt.

## Left
- Done: real-browser checks on the Atlas sidebar over a fake HA (temp harness %TEMP%/claude/compasscard: server.py
  <worktree> 8913, atlas.html, shots.py, kept.py): card desktop + phone, hold ring, +10 preview, Save ->
  settings_set {fabric_bearing_deg: 20}, Escape; a drag then a page reload keeps the turn (theta 2.2934 both).
  Screenshots: %TEMP%/claude/compasscard/shot_*.png. Only console error: a plan image 404 (harness has no images).
- Left: GitHub CI green on the head; delete this file (last commit).
