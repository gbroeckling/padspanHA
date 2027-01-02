# Appendix D. For developers

[Contents](README.md)

How PadSpan is put together, the rules its code keeps, and every websocket command it registers.
For contributing: the README's [Development](../../README.md#development) section. The longer design
notes are in `docs/` and are linked from each part.

## The shape of it

PadSpan HA is one Home Assistant custom integration, `custom_components/padspan_ha/`:

- **The backend** (Python): reads Home Assistant's Bluetooth data, ESPresense and Tasmota over MQTT,
  and the area, floor, device and entity registries; works out rooms and positions every poll
  (`presence_coordinator.py`); keeps its data in `.storage/padspan_ha.*` stores; creates the entities
  in `sensor.py`, `binary_sensor.py`, `device_tracker.py` and `light.py`; and answers the panel over
  Home Assistant's websocket.
- **The panel** (plain JavaScript modules, no build step): `www/padspan-ha/`, with `panel.js` as the
  shell and one module per screen under `views/`. The sidebar Atlas is `lights_panel.js`.
- **PadSpan Bright** is generated from the same source (`scripts/bright_build.py`), without the
  presence tracking.

A poll, in short: Bluetooth readings from every receiver → per-device smoothing over time → a room
vote and, with three or more placed receivers, a position on the floor plan in metres → the entities
and the live picture every open panel asks for.

## The fabric

**The metric fabric is the truth.** Room shapes, receiver positions, signal walls, beacon pins and
light positions live in **metres**, in the FabricStore (`.storage/padspan_ha.fabric`). A floor-plan
picture is used to trace a building once and to look at afterwards. No working code may derive a
position from a picture, its pixel size, a map's 0–1 fraction space, a map id or a per-picture
transform. `tests/test_photo_divorce.py` holds this; three files remain quarantined
(`calibration.js`, `traceback.js`, `radio_map.js`), and the guard fails if that list goes stale
either way.

| Store | File | Owns |
|---|---|---|
| FabricStore | `padspan_ha.fabric` | Room geometry, receiver, beacon and light positions, signal walls (all in metres) |
| ModelStore | `padspan_ha.model` | Floors, room metadata, adjacency, receiver room and floor, map transforms |
| MapsStore | `padspan_ha.maps` | The floor-plan pictures and their metadata |

Every write goes through a store method (`ModelStore.async_remove_room`, `FabricStore.async_remove_room`
…), never through the stored blob: a handler that edits the data directly misses whatever has moved
to the fabric since. A receiver's height (`z_m`) is measured from its own floor, never absolute.
More: [The mapping suite](../03_MAPPING_SUITE.md).

## Cache busting

Home Assistant serves a custom panel's files with aggressive browser caching, so every panel file's
address carries a stamp. A wrong stamp doesn't look like caching; it looks like your code not working.

| Symbol | Where | Meaning |
|---|---|---|
| `BUILD_VERSION` | `build_info.py` | The version, shown in the sidebar and Diagnostics |
| `BUILD_ID` | `build_info.py` | The release stamp, rewritten by `scripts/release.py` |
| `ASSET_ID` | `build_info.py` | `BUILD_ID` plus a digest of the frontend files: what addresses carry |

`build_info._frontend_digest()` hashes every `.js`, `.css` and `.html` file's path, size and time
under `www/`; `panel.py` registers the panel with `?v=<VERSION>&b=<ASSET_ID>`; `panel.js` reads `b`
off its own `import.meta.url` and uses it for every view it imports. So one stamp flows from the files
on disk to every view, and moves whenever any frontend file does. A view imports another as
`` await import(`./x.js${new URL(import.meta.url).search}`) ``. More:
[UI cache busting](../06_UI_CACHE_BUSTING.md).

## RSSI vector capture

Capture records the input the positioning actually used (the full `{receiver: rssi}` reading per
tracked device per poll) beside the answer it gave, so the same walk can be run again offline against
changed code and the difference stated as a number. Off by default:
**Settings → Features → RSSI Vector Capture**, then **Health → ⏺ Record**, **Mark room** in each room,
**⏹ Stop** and **Export .jsonl**.

- Only named or followed devices are recorded.
- A session stops itself at its duration (1 to 60 minutes), at 25 MB, or when the integration
  unloads.
- `tests/test_capture_replay.py` has `load_capture()` and `replay()`: a golden regression (the
  replayed room equals the recorded one) and an accuracy score against the rooms you marked.
- The accuracy benchmark tools read the same files: [appendix C](C-accuracy-benchmark.md).

More: [RSSI vector capture](../08_RSSI_VECTOR_CAPTURE.md).

## Hard-won rules

Each came from a real mistake; the full text with the story is in
[Hard-won rules](../09_HARD_WON_RULES.md).

1. A frontend change you can't see is not a frontend change.
2. `node --check` doesn't run the code.
3. Look at it rendered.
4. The fabric is the truth, and every write goes through its store.
5. A sidecar that nothing fills is worse than no sidecar.
6. An index difference that means something must be computed that way.
7. Guards that list their targets by hand go stale.
8. A fixture that can't fail is worse than no fixture.
9. Record what the pipeline used, not what it produced.
10. Test it against the site it will run on.
11. Deploy, restart, and click the button.
12. Two views that draw one thing must share a contract, not a guess.
13. When something "no longer works", check what it is still reading.

## Working in the repository

- Several sessions often work at once: each in its own worktree and branch. Release notes are files in
  `changelog.d/`, never a section written into `CHANGELOG.md` by hand. Releases go through
  `scripts/release.py` only. The repository's `CLAUDE.md` has the rules.
- A new third-party import goes into `requirements_test.txt` in the same commit
  (`tests/test_requirements_declared.py`).
- Names from devices, receivers and rooms are always set as text, never as markup
  (`tests/test_hostile_names.py`).
- PadSpan never changes another integration's devices or entities on its own; a test fails if new code
  tries to.
- The manual's reference tables (chapters 12, 14, 20 and the table below) are made by
  `scripts/build_manual_reference.py` and pinned by `tests/test_manual_reference.py`. When that test
  fails, run the script and commit what it wrote.

## The PadSpan iPhone app

The app (a native SwiftUI app, signed in to Home Assistant) talks to PadSpan over Home Assistant's websocket.
Its commands are administrators' only, as a room scan is.

- **The Atlas page for the app is `/padspan-app`.** `panel.py` registers it on every start, with no sidebar entry,
  on every tier and whether the Atlas page is on or not. Home Assistant's search lists every panel, so it shows
  there as `padspan-app`. It is the Atlas (`lights_panel.js`, its panel config saying `app`): the house alone,
  filling the screen (the wall's layout and fitted map, one drawing), every touch control always shown, nothing
  that leads off the page, and a phone's behaviour otherwise: the page is marked `data-app` beside `data-wall`,
  and nothing a wall does for being one is done there (no fading controls, no Wake Lock, no night dimming, no
  burn-in shift, no floors in turn; Live Aboard frames, keeps a turned view and opens its cards as on a phone; a
  room's sheet is a phone's size). Settings' open screens name it the app's, and the report counts no wall for
  it. An older PadSpan has no such page: the app falls back to `/padspan-lights?kiosk=1`, then `/padspan-ha`.
- **A room scan's own world.** `padspan_ha/maps_scan_create` answers a RoomPlan scan with `arkit`: `frame`
  (`"arkit_world"`), `map_id`, `floor_id`, `placed` (`"upload"`, `"hand"` once lined up by hand, or `false` when
  it is not placed among the rooms), `floor_y_m` (the scan's floor in the session's world), `turn_rad`,
  `shift_m`, `size_m`, `to_house: {a, b}` and `reference_origins`. A pose (X, Y, Z) of the AR session that made
  the scan lands at `[x_m, y_m] = a · [X, Z] + b` on that floor, its height over the floor `Y − floor_y_m`.
  RoomPlan writes the scan's surfaces in that session's world frame, the frame ARKit gives the camera's poses in;
  the export's `referenceOriginTransform` is kept in `reference_origins` and never applied (`roomplan_import.py`
  says why). `a` and `b` are read off the same chain every point of the scan takes (`scan_history.arkit`), as the
  plan is placed at that moment: lining the plan up again changes them.
  `padspan_ha/scan_arkit {map_id}` answers `{ok, arkit}`, the same block as the placement stands now, so the AR
  view can read it again; it writes nothing. Refused: `no_scan_world`.
- **The phones the app can walk with, and its markers:** `padspan_ha/live_snapshot {slim: true}` gives the slim
  copy whenever it is asked (the phones and every placed thing, without unknown Bluetooth addresses or raw
  advertisements); the panels ask for it only with Optimize for scale on. A phone heard by its Bluetooth identity
  is an object of kind `private_ble` with its `padspan_id`.
- **Who is followed and who carries what, by PadSpan ID:** every object in `live_snapshot` (full or slim) has
  `followed: true` when `settings.followed_addrs` names it (by its key, address, canonical id or entity id, case
  aside; no such field otherwise), and `carried_by: ["person.…", …]`, the people whose `settings.atlas_3d_carries`
  lists its key or canonical id, in id order (no such field when nobody carries it). Go by these and the object's
  `padspan_id`, not by the keys in the settings: a phone's Bluetooth key goes to administrators only
  (`ws_common`'s phone-key rule, Enhanced security on or off), and anyone else gets each key, in the settings and
  everywhere else, as a stand-in (`irk:hidden-` and 12 hex digits) that PadSpan turns back into the key when it is
  sent back.
- **Walk for true positions** (`lidar_walk.py`):
  - `padspan_ha/walk_start {map_id, device_id}`: a placed scan's map and the phone: `device_id` is the
    `padspan_id` the live snapshot gives it (`ps_` and 12 hex), so the app never sends a key; an address the phone
    uses now is taken too. Its packets are sampled live from then on, on every address it uses. Answers
    `walk_id`, `map_id`, `floor_id`, `poll_s`, `silent_s`, `hold_s`, `max_s`, `addresses`, `sampler`,
    `floor_band_m` and `arkit` (the block above). Refused: `no_scan_world`, `not_placed`, `line_up_here` (its
    plan was moved to another floor since it was placed: line it up on that floor first), `unknown_device`,
    `busy`, `stopping`.
  - `padspan_ha/walk_pose {walk_id, t, x, y, z, yaw}`: one pose, `t` on the phone's clock in unix seconds, `x y z`
    in the session's world in metres, `yaw` in radians about +Y. Answers `poses`. Send them as they are taken:
    the clocks' difference is taken from when they arrive. While ARKit's tracking is limited, send
    `{walk_id, t, lost: true}` instead, with no place: it says the app is there and is never placed or saved.
    Refused: `not_found`, `ended`, `saved`, `stopping`, `too_long`, `invalid_format` (no place and no `lost`).
  - `padspan_ha/walk_stop {walk_id}`: answers `saved`, `rooms`, `points` (each `x_m`, `y_m`, `room`,
    `device_height_m`, `receivers`), `skipped` and `why` (`poses_below_floor`, `poses_above_floor`,
    `poses_floor_unknown`, `readings_without_pose`, `readings_off_floor`, `spots_too_few_readings`), `poses`,
    `readings`, `receivers`,
    `cadence_s`, `carry_m`, `clock_offset_s`, `floor_id`, `floor_band_m`, `backup_id` and `heldout_seq` (the
    held-out test run again; a walk's points are test spots too, so its score is its own, not a before and
    after). Asked again by the same user, the same answer with `again`. Refused before anything is written, the
    walk kept for another stop: `no_scan_world`, `not_placed`, `line_up_here`, `not_ready`, `backup_failed`. Also refused:
    `stopping`, `ended`, `not_found`.
  - A pose's floor goes by the feet: the walk's carry height (`carry_m`) is measured where the phone can be on no
    other floor, in the scan's own room, as high over its floor there as a hand holds a phone on a walk (0.9 to
    2.1 m) and under its top (its walls' top, or a floor drawn over it, such as a loft), never where the walk starts,
    which may be another floor or the stairs. A pose is off the scan's floor where its feet are nearer another
    floor's walking surface (the house's floor heights and each room's raise; a storey of the scan's walls where no
    floor is drawn). `floor_band_m` is that band for the feet in the scan's own room. A walk never in the scan's room
    has no carry measured (`carry_m` is null): a pose of it counts as on the scan's floor only where it would,
    carried at 0.9 m and at 2.1 m alike, and `poses_floor_unknown` counts the rest. `device_height_m` is over the
    floor of the room the point is in.
  - Only `walk_stop` saves. With no word from the app for `silent_s` (65 s: the app's own longest wait for an
    answer and for a reconnect), sampling pauses, keeping what it heard, and starts again with the next pose or
    `lost`. A walk is kept for its stop until `hold_s` (an hour) after the app was last heard; then it ends with
    nothing saved, and so does a walk of the same phone when a new one is started. It samples for an hour at most
    (`max_s`); after that every pose is refused with `too_long` and the walk waits for its stop. An ended walk's
    `ended` says why.

## The iPhone key reader

A spare iPhone can read a visitor's phone key, as the IRK Capture ESP32 does: the visitor's iPhone pairs
with it, and a Mac beside it reads the key from the reader iPhone's Bluetooth log and offers it to
PadSpan. The commands are in `ws_key_reader.py`, every one for administrators only:

1. The Mac's service says `padspan_ha/key_reader_hello` every minute (its name, its version, whether
   the reader's Bluetooth logging profile is on and when it ends). A reader heard from in the last
   3 minutes is listed by `padspan_ha/key_reader_state`.
2. The owner presses **Add a phone**: `padspan_ha/key_reader_arm` (1 to 30 minutes, 10 if not said).
   PadSpan fires the event `padspan_key_reader` with `state: armed` and `until`
   ([chapter 14](14-home-assistant-reference.md)); `padspan_ha/key_reader_disarm`, or the minutes
   running out, fires it with `state: disarmed`. The service taps the reader's pairing request only
   while armed.
3. The visitor pairs; the service sends the key with `padspan_ha/irk_offer`. It is accepted only while
   armed, read the way `padspan_ha/irk_validate` reads a key, and kept in memory only: 30 minutes, ten
   offers at most (the oldest goes first), the same key again being the same offer. The event says
   `state: offer` with the `offer_id`.
4. The owner names it and picks the person, or types a new one: `padspan_ha/irk_offer_save` takes a
   backup of PadSpan's settings (the key store) first, then saves it the way the key reader's steps in
   the panel do (`ws_irk.add_key`, `ws_objects.set_label`, `ws_settings.add_carried`), followed unless
   `follow` is `false`. A key PadSpan already has is not added again: it is named again and given to
   the person (`already: true`). It makes the Home Assistant person when `new_person_name` is given,
   and adds PadSpan's tracker for the key to that person: at once when the tracker is there
   (`tracker: "added"`), otherwise when PadSpan makes it, once the phone is heard (`"when_heard"`,
   kept across restarts; the key's latest save decides, and removing the key from PadSpan drops it).
   What could not be done is in `could_not` (`name`, `person`, `carries`,
   `tracker`). `padspan_ha/irk_offer_discard` drops an offer. The panel's own saves give a key to its
   person with `padspan_ha/atlas_carries_add`, one key added to the list as the server has it.

An irk-capture ESP32 in Home Assistant is a key reader too. `padspan_ha/key_reader_state` lists each
as `boards` (`board_id`, its name, the name it advertises as `ble_name`, `online`, `status`, `profile`,
`advertising`, `preparing`, `offline_since`, `problem`, `result`). For the board armed, `result` holds what came of
the last phone, `{kind, at, ble_name}`: `captured`, `no_irk`, `failed` or `reconnected` (a phone paired
before came back: no new key, nothing pressed), when, and the name the phone saw. It stays until the
next phone connects, the next arming or disarm, so a short Status between two polls is not missed. `padspan_ha/key_reader_arm` with a `board_id`
readies that board in the background: its BLE Profile set to Heart Sensor (it restarts; `status` says
`restarting`, and `online` stays true, until it is back or 90 seconds pass without it), its advertising turned on if
it was off, and Refresh BLE Identity pressed. While armed,
PadSpan watches the board's Status, offers the key on its IRK sensor when the Status says `captured`
(on firmware with no Status entity, each key the IRK sensor shows), the way `irk_offer` does, fires `state: no_irk` with the `board_id` when a phone paired without sharing its key, and
presses Refresh BLE Identity after each phone (and turns advertising on again if it went off); the board stays `preparing` until it shows its new name
(10 seconds at most). Each offer, in `key_reader_state` and in the event, says its `source`
(`irk_capture`, `pasted` or `iphone_reader`) and, for a board's capture, its `board_id`. Disarm, the minutes running out, PadSpan unloading or Home Assistant stopping
put back what it changed, once the board is there again: its profile (one more restart, listed as
`restarting` and online as above), then its advertising. The profile is put back only while the board
still shows Heart Sensor: a board on any other profile has its own, put back already or chosen since by
the owner, and keeps it; advertising that PadSpan turned on still goes off. A call to an unavailable entity is not taken as
done. Arming the board while its put-back is still running takes the put-back over: never refused as
offline, it waits for a restart the put-back started, and carries over what the board had before
PadSpan's first change, so its own end puts that back, unless the board shows another profile than
Heart Sensor by then: that one is put back. Home Assistant's stop waits for the put-backs in its first
stage, its shutdown jobs (PadSpan adds one when it starts), before `homeassistant_stop`: the armed board is put back as its arming ends, a
put-back already running is waited for, and each gets 15 seconds at most (Home Assistant gives that stage
20). Only then does ESPHome still mark a board that restarts unavailable, so the put-back sees it come
back and turns its advertising off after the profile; from `homeassistant_stop` on it marks nothing
unavailable, and closes its connections only at the close. Arming a board while Home Assistant stops is
refused with `stopping`. A put-back that fails is kept in memory
for that board until it is done: `key_reader_state` shows it as the board's `problem` `restore` while the board still shows what it would change, and it is
tried again at that board's next arming or at a disarm while the board is there (a restart of Home
Assistant forgets it). A board that is offline is refused with `board_offline`; a board with no Status
entity is online when any of its entities is. A key pasted from
anywhere, including everything from the password box of the Mac's Keychain entry, is offered with
`padspan_ha/irk_offer_text`, with no need to arm.

The key is in no answer, no event and no log line: an offer goes by its `offer_id`, and the key
stays in memory until it is in PadSpan's own key store or dropped. A restart forgets the readers, the
offers and being armed. A house with no reader is never armed and is offered nothing.

## Websocket commands

Every command the integration registers, read from the code: each handler with
`@websocket_command` that the integration registers. **Administrator** says `always` for a handler
marked `require_admin`, and `with Enhanced security` for one that needs an administrator while
Enhanced security is on ([chapter 21](21-users-and-security.md)). A handler can also refuse parts of
a request inside it. These are the panel's own commands, not a stable public interface: they change
between versions. For automations, use the entities, services and events in
[chapter 14](14-home-assistant-reference.md). More: [Websocket API](../02_WEBSOCKET_API.md).

<!-- generated:websocket (scripts/build_manual_reference.py) -->
386 commands. Each takes `id` and `type` as well; a field marked (optional) may be left out.

| Command | Fields | Administrator | Module | What it does (its handler's first sentence, or a line written for this table) |
|---|---|---|---|---|
| `padspan_ha/adaptive_fingerprints_get` | – | – | `ws_adaptive.py` | Return raw adaptive learning fingerprints for heatmap visualization. |
| `padspan_ha/adaptive_reset` | – | with Enhanced security | `ws_adaptive.py` | Clear all adaptive learning data. |
| `padspan_ha/adaptive_status_get` | – | – | `ws_adaptive.py` | Return adaptive learning summary stats, and the rooms where the location checks hold it back. |
| `padspan_ha/adverts_held` | – | – | `snapshot_builder.py` | The adverts a big crowd's live update leaves out (held_adverts), for a screen that lists adverts, when it opens (panel.js _mergeHeldAds). |
| `padspan_ha/ai_usage_get` | – | always | `ai_usage.py` | Settings → AI's line: this month's reads, estimate and stops (summary). |
| `padspan_ha/ai_wizard_check_claude` | – | always | `ai_wizard.py` | Checks that PadSpan's AI Task can answer (an account with credit) before an AI map-building run starts. |
| `padspan_ha/ai_wizard_info` | `surface` (optional), `kiosk` (optional), `live` (optional) | always | `ai_wizard.py` | {reason, offer, wizard, tier, trial_offerable}: the rule's answer for this screen, and where this house is with the helper (settings.ai_map… |
| `padspan_ha/ai_wizard_mark` | `what`, `surface` (optional), `step` (optional), `setup_step` (optional), `page` (optional), `map_id` (optional), `floor_id` (optional), `scale_session` (optional), `rooms_session` (optional) | always | `ai_wizard.py` | One thing the person did with the helper: shown and opened (by where), a step reached (where it reopens), Not now, Don't ask again, came ba… |
| `padspan_ha/alert_places_save_now` | `seen` (optional) | always | `ws_follow.py` | Saves where the alerts and the alarms go now, for a house still waiting for the update's save, after showing it. |
| `padspan_ha/area_add` | `name`, `floor_id` (optional) | always | `ai_wizard.py` | Creates a Home Assistant area of this name, on this floor, for a room drawn in Mapping → Edit. |
| `padspan_ha/area_delete` | `area_id` | always | `ws_follow.py` | Delete an HA area and clean up PadSpan room_meta. |
| `padspan_ha/atlas_carries_add` | `person`, `key` | always | `ws_settings.py` | Adds one key to what a person carries (Live Aboard's People & devices), the rest of the list kept as the server has it: how the panel's key saves give a key to its person. Answers {carried, atlas_3d_carries}. |
| `padspan_ha/auto_diagnostics` | – | – | `ws_diagnostics.py` | Run quick health checks and return pass/fail with recommendations. |
| `padspan_ha/bright_import` | – | always | `ws_bright_import.py` | Back up, refuse a non-empty target, copy the house, reload. |
| `padspan_ha/bright_import_status` | – | – | `ws_bright_import.py` | Whether a PadSpan Bright house is on this Home Assistant, whether it was imported, and whether it can be. |
| `padspan_ha/c4local_check` | – | always | `c4local_install.py` | Check for an update: the newest release's version (pressed by an administrator). |
| `padspan_ha/c4local_install` | – | always | `c4local_install.py` | Install or update (pressed by an administrator). |
| `padspan_ha/c4local_status` | – | always | `c4local_install.py` | Settings' OS 2 Local for Control4 card and the Overview's offer: what is there now (reads only). |
| `padspan_ha/c4local_undo` | – | always | `c4local_install.py` | Undo (pressed by an administrator): never locked behind the licence. |
| `padspan_ha/calibration_beacon_profiles` | – | – | `ws_calibration.py` | Compute per-beacon signal profiles grouped by model. |
| `padspan_ha/calibration_change_undo` | `change_id` | with Enhanced security | `ws_calibration.py` | Puts back a change of calibration points made by a press (a check moved or removed): each point exactly as it was stored, after a backup. |
| `padspan_ha/calibration_clear` | – | always | `ws_calibration.py` | Delete all calibration points and reset the model. |
| `padspan_ha/calibration_clear_map` | `map_id` | always | `ws_calibration.py` | Delete all calibration points collected on a specific map. |
| `padspan_ha/calibration_compute_model` | – | with Enhanced security | `ws_calibration.py` | Trigger full calibration model recomputation. |
| `padspan_ha/calibration_delete_point` | `point_id` | with Enhanced security | `ws_calibration.py` | Delete a single calibration point by ID. |
| `padspan_ha/calibration_get` | – | – | `ws_calibration.py` | Return all calibration points and the cached model stats. |
| `padspan_ha/calibration_health_check` | – | – | `ws_calibration.py` | Analyse calibration data quality for the Health Reminder notification. |
| `padspan_ha/calibration_move_points` | `moves`, `sources` | with Enhanced security | `ws_calibration.py` | Calibration's Radio verifier: moves its own checks of a moved receiver with it, after a backup of the calibration points; its Undo is kept on the server. |
| `padspan_ha/calibration_relearn_radio` | `source`, `gain_db` | with Enhanced security | `ws_calibration.py` | Shift stored RSSI readings for a scanner after an antenna upgrade/downgrade. |
| `padspan_ha/calibration_remove_checks` | `point_ids`, `sources` | with Enhanced security | `ws_calibration.py` | Calibration's Radio verifier: removes its own checks of the receivers named, after a backup of the calibration points; its Undo is kept on the server. |
| `padspan_ha/calibration_retrain_rf` | – | with Enhanced security | `ws_calibration.py` | Force retrain the Random Forest model (picks up metre-space data). |
| `padspan_ha/calibration_room_walk_preview` | `room`, `polls` | with Enhanced security | `ws_calibration.py` | Walk a room: the summary shown before Save (room_walk.py). |
| `padspan_ha/calibration_room_walk_remove` | `room` | with Enhanced security | `ws_calibration.py` | Remove one room's walk (its room_walk points only), after a calibration backup (none: nothing removed). |
| `padspan_ha/calibration_room_walk_save` | `room`, `map_id` (optional), `device_id` (optional), `duration_s` (optional), `polls`, `replace` (optional) | with Enhanced security | `ws_calibration.py` | Save a walk the user confirmed, as room_walk points at the room's centre. |
| `padspan_ha/calibration_save_point` | `point` | with Enhanced security | `ws_calibration.py` | Save one calibration point (position + per-scanner RSSI readings). |
| `padspan_ha/calibration_swap_radio` | `old_source`, `new_source` | with Enhanced security | `ws_calibration.py` | Replace every occurrence of old_source with new_source in calibration data. |
| `padspan_ha/calibration_unpinned_auto_remove` | – | with Enhanced security | `ws_calibration.py` | Remove the automatic points of every beacon that is no longer pinned, after a calibration backup (none: nothing is removed). |
| `padspan_ha/capture_delete` | `session_id` | always | `ws_capture.py` | Remove one recorded session file by id. |
| `padspan_ha/capture_get` | `session_id`, `offset` (optional), `limit` (optional) | always | `ws_capture.py` | One page of a session file — the export transport. |
| `padspan_ha/capture_list` | – | always | `ws_capture.py` | Recorded sessions, newest first. |
| `padspan_ha/capture_mark` | `room`, `keys` (optional), `x_m` (optional), `y_m` (optional) | always | `ws_capture.py` | Stamp ground truth: the operator asserting where a device really is. |
| `padspan_ha/capture_replay` | `session_id`, `settings` (optional) | always | `ws_capture.py` | Replays a finished recording through the room smoothing and scores the rooms it gives. |
| `padspan_ha/capture_start` | `minutes` (optional), `label` (optional), `keys` (optional), `ground_truth` (optional), `include_calibration` (optional) | always | `ws_capture.py` | Open a recording session against the live coordinator state. |
| `padspan_ha/capture_status` | – | always | `ws_capture.py` | Live session state; polled by the Health tab while recording. |
| `padspan_ha/capture_stop` | – | always | `ws_capture.py` | Close the running session. |
| `padspan_ha/cleanup_act` | `point`, `action` | always | `ws_cleanup.py` | Keep, count less, move or delete a listed point, calibration backed up first. |
| `padspan_ha/cleanup_get` | `force` (optional) | always | `ws_cleanup.py` | The Cleanup card's list: the receivers and the points its check suspects, and the changes made from it. |
| `padspan_ha/cleanup_preview` | `point` (optional), `source` (optional), `action` (optional) | always | `ws_cleanup.py` | What a change on the Cleanup card would do, before it is made: to a listed point, or to a receiver (source). |
| `padspan_ha/cleanup_radio_act` | `source`, `action` | always | `ws_cleanup.py` | A listed receiver: move it where its signal fits, set its older readings aside, or say it is placed right. |
| `padspan_ha/cleanup_undo` | `undo` | always | `ws_cleanup.py` | Put back one change made on the Cleanup card, exactly as it was. |
| `padspan_ha/companion_discover` | – | – | `ws_companion.py` | Discover HA Companion App phones that have BLE Transmitter enabled. |
| `padspan_ha/companion_follow` | `ibeacon_key`, `device_name`, `entity_id` (optional) | with Enhanced security | `ws_companion.py` | One-click "Follow This Phone" action for Companion App phones. |
| `padspan_ha/companion_unfollow` | `ibeacon_key`, `device_name` (optional) | with Enhanced security | `ws_companion.py` | Remove a Companion App phone from followed list and delete its label. |
| `padspan_ha/device_how_known` | `object` | – | `ws_objects.py` | The device window's "How we know": left off the snapshot, which goes to every screen every 5 s, and worked out from the fields the window a… |
| `padspan_ha/device_registry_add_identity` | `padspan_id`, `kind`, `value` | with Enhanced security | `ws_devices.py` | Link an additional volatile key to an existing device. |
| `padspan_ha/device_registry_delete` | `padspan_id` | with Enhanced security | `ws_devices.py` | Delete a device from the Device Registry. |
| `padspan_ha/device_registry_label_set` | `padspan_id`, `label` | with Enhanced security | `ws_devices.py` | Set label on a device by padspan_id. |
| `padspan_ha/device_registry_list` | – | – | `ws_devices.py` | Return all devices in the Device Registry. |
| `padspan_ha/device_registry_merge` | `keep_id`, `absorb_id` | with Enhanced security | `ws_devices.py` | Merge two devices in the Device Registry. |
| `padspan_ha/device_registry_migrate` | – | with Enhanced security | `ws_devices.py` | Trigger migration from ObjectStore to DeviceRegistry. |
| `padspan_ha/emergency_force_off` | – | – | `emergency_test.py` | Turns every emergency light off. |
| `padspan_ha/emergency_member` | `entity_id`, `on` (optional) | – | `emergency_test.py` | Switches one emergency light by hand, from the test button's card. |
| `padspan_ha/emergency_status` | – | – | `emergency_test.py` | The emergency lighting test: whether it is on, and its lights. |
| `padspan_ha/emergency_test` | `on` | – | `emergency_test.py` | Starts (`on`) or ends the Atlas's emergency lighting test. |
| `padspan_ha/energy_get` | – | – | `energy.py` | The rooms, devices, house figures, price, currency, health and staleness: any logged-in user, as Home Assistant's own Energy data is. |
| `padspan_ha/energy_spikes` | – | always | `energy.py` | Who was home at the spikes: an administrator's, and the data stays on the house. |
| `padspan_ha/entity_delete` | `entity_id` | always | `ws_follow.py` | Remove an entity from the HA entity registry. |
| `padspan_ha/espresense_companion_import` | – | always | `ws_devices.py` | Import floors, rooms, and scanner positions from ESPresense Companion. |
| `padspan_ha/fabric_beacon_height_set` | `key` (optional), `z_m` (optional), `heights` (optional) | with Enhanced security | `ws_fabric.py` | fabric_light_height_set for a fixed beacon (by its key), on the same gate as pinning one: only its height; x, y and room stay. |
| `padspan_ha/fabric_beacon_position_set` | `key`, `x_m`, `y_m`, `floor_id` (optional), `room` (optional), `kind` (optional), `label` (optional), `z_m` (optional) | with Enhanced security | `ws_fabric.py` | Pin a beacon in real-world metres. |
| `padspan_ha/fabric_beacon_remove` | `key` | with Enhanced security | `ws_fabric.py` | Un-pin a beacon from the positioning fabric. |
| `padspan_ha/fabric_correct_room` | `floor_id`, `room`, `geometry`, `source_map_id` (optional) | with Enhanced security | `ws_fabric.py` | Directly correct one room's real-world shape in the FabricStore. |
| `padspan_ha/fabric_floor_elevations_set` | `floors` | with Enhanced security | `ws_fabric.py` | Upsert per-floor elevation data (floor-to-floor height / base elevation). |
| `padspan_ha/fabric_floor_finalize` | `floor_id`, `committed` | always | `ws_fabric.py` | Finalize (lock) or unlock a floor's fabric. |
| `padspan_ha/fabric_health` | – | – | `ws_fabric.py` | Runs the checks on the house layout (floors, rooms, receivers, calibration). |
| `padspan_ha/fabric_light_height_set` | `entity_id` (optional), `z_m` (optional), `heights` (optional) | with Enhanced security | `ws_fabric.py` | Set only the height of a placed device (any placement record: a light, a fan, a sensor, a lock), x/y untouched: {entity_id, z_m} or {height… |
| `padspan_ha/fabric_light_position_set` | `entity_id`, `x_m`, `y_m`, `floor_id` (optional), `color` (optional), `shape` (optional), `rotation` (optional), `width_cm` (optional), `height_cm` (optional), `margin_cm` (optional), `label` (optional), `z_m` (optional) | with Enhanced security | `ws_fabric.py` | Place a light in real-world metres. |
| `padspan_ha/fabric_light_remove` | `entity_id` | with Enhanced security | `ws_fabric.py` | Un-place a light (it returns to automatic room clustering). |
| `padspan_ha/fabric_map_reanchor` | `map_id`, `origin_x_m` (optional), `origin_y_m` (optional), `rotation_rad` (optional), `scale_x_m` (optional), `scale_y_m` (optional), `shear_rad` (optional) | always | `ws_fabric.py` | Explicitly redefine a map's placement. |
| `padspan_ha/fabric_map_transform_set` | `map_id`, `transform` | always | `ws_fabric.py` | Set the affine transform for a map (frac ↔ metres). |
| `padspan_ha/fabric_open_edges_apply` | `action`, `set_barriers` (optional), `remove_barrier_ids` (optional) | with Enhanced security | `ws_fabric.py` | The Open edges tool's one write (Mapping → Edit → Signal walls): the open edges, what is left of a wall one replaces and the walls it remov… |
| `padspan_ha/fabric_reset_spatial` | – | always | `ws_fabric.py` | Clears receiver and beacon positions and walls, after an automatic backup; rooms are kept. |
| `padspan_ha/fabric_resync` | – | with Enhanced security | `ws_fabric.py` | Wipe all ha_sync scanner entries and rebuild clean from HA + snapshot. |
| `padspan_ha/fabric_rf_barrier_rails_stamp` | `rails` | with Enhanced security | `ws_fabric.py` | Gives older open wall edges the railing they were drawn with. |
| `padspan_ha/fabric_rf_barrier_remove` | `barrier_id` | with Enhanced security | `ws_fabric.py` | Remove an RF barrier by id. |
| `padspan_ha/fabric_rf_barrier_set` | `barrier` | with Enhanced security | `ws_fabric.py` | Add or update an RF barrier in real-world metres, by id. |
| `padspan_ha/fabric_room_add` | `room`, `floor_id` (optional) | with Enhanced security | `ws_fabric.py` | Add a PadSpan-native room (no HA area needed). |
| `padspan_ha/fabric_room_remove` | `room` | with Enhanced security | `ws_fabric.py` | Remove a room from the fabric: geometry, metadata, adjacency, scanners. |
| `padspan_ha/fabric_rooms_merge` | `floor_id`, `keep`, `rooms` | with Enhanced security | `ws_fabric.py` | Merges rooms into one: the kept room's outline goes round the others, which are then deleted. |
| `padspan_ha/fabric_rooms_reconcile` | `floor_id` | with Enhanced security | `ws_fabric.py` | Re-derive this floor's provenance-clean rooms from their maps' current placements. |
| `padspan_ha/fabric_scanner_position_set` | `source`, `x_m`, `y_m`, `z_m` (optional), `floor_id` (optional) | with Enhanced security | `ws_fabric.py` | Set a scanner's real-world position in metres. |
| `padspan_ha/fabric_scanner_remove` | `source` | with Enhanced security | `ws_fabric.py` | Remove a scanner from the positioning fabric. |
| `padspan_ha/fabric_scanner_z_set` | `source`, `z_m` | with Enhanced security | `ws_fabric.py` | Set only a scanner's mounting height (z stays through map syncs). |
| `padspan_ha/fabric_scanners_place` | `places`, `remove` (optional), `note` (optional) | with Enhanced security | `ws_fabric.py` | Calibration's Radio verifier: puts receivers at new places (a nudge, two dots swapped, a dot moved where the phone was found) or takes them off the plan, in one write after a backup of the fabric. |
| `padspan_ha/fabric_sync_mode_set` | `mode` | with Enhanced security | `ws_fabric.py` | Switch fabric sync mode: 'auto' (sync from HA) or 'manual' (standalone). |
| `padspan_ha/fabric_truth_candidates` | `floor_id` | – | `ws_fabric.py` | Read-only preview of every form of truth a floor's layout can come from, so the user can compare and pick the most accurate one BEFORE anyt… |
| `padspan_ha/factory_reset` | `confirm` | always | `ws_factory_reset.py` | Erase every PadSpan HA persistent store and reset to factory defaults. |
| `padspan_ha/findmy_unlink` | `key`, `address` (optional) | with Enhanced security | `ws_objects.py` | "Not this tag": undo a Find My tag's last address link (findmy.py FindMyBridge.unlink). |
| `padspan_ha/flood_reset` | `entity_id` | – | `websocket.py` | Resets one leak, smoke, gas or CO alarm (the banner's Reset). |
| `padspan_ha/floor_stack_check` | – | always | `floor_stack.py` | Whether each floor sits over the one below, by the house's stairwells, outside walls and scans of several storeys, and the move suggested w… |
| `padspan_ha/floor_stack_move` | `floor_id`, `shown` (optional), `accept_warning` (optional) | always | `floor_stack.py` | Move a floor as a whole by the check's suggestion, after a backup: its plans, everything on it and the robovac. |
| `padspan_ha/floor_stack_preview` | `floor_id` | always | `floor_stack.py` | What moving a floor over the one below would move. |
| `padspan_ha/floor_stack_undo` | `floor_id`, `shown` (optional) | always | `floor_stack.py` | Undo a floor's newest move: each record put back while still as the move left it. |
| `padspan_ha/floorplan_import_roomplan` | `roomplan_base64` | always | `ws_floorplan_import.py` | Parse an Apple RoomPlan JSON export into levels + room polygons. |
| `padspan_ha/floorplan_import_sh3d` | `sh3d_base64` | always | `ws_floorplan_import.py` | Parse a Sweet Home 3D (.sh3d) file into levels + room polygons. |
| `padspan_ha/follow_alert_alarms_remove` | `addr`, `stops` (optional) | with Enhanced security | `ws_follow.py` | Stops the house's alarms going to the places one alert gives them beyond its own places, after a confirm. |
| `padspan_ha/follow_alert_delete` | `addr` | with Enhanced security | `ws_follow.py` | Delete a follow-alert configuration for a tracked object. |
| `padspan_ha/follow_alert_get` | – | – | `ws_follow.py` | Return all saved follow-alert configurations (persisted in AlertStore). |
| `padspan_ha/follow_alert_save` | `addr` (optional), `config` (optional) | with Enhanced security | `ws_follow.py` | Save follow/alert configuration for a tracked object. |
| `padspan_ha/forensics_clear` | – | always | `ws_forensics.py` | Delete all recorded forensics sessions (irreversible). |
| `padspan_ha/forensics_license_activate` | `key` | always | `ws_forensics.py` | Validate a PadSpan Pro licence key against traks.ca and, if valid, store it and enable forensics. |
| `padspan_ha/forensics_license_reveal` | – | always | `ws_forensics.py` | Return the licence key itself — admin only, on explicit request. |
| `padspan_ha/forensics_query` | `from_ts`, `to_ts` | always | `ws_forensics.py` | Return devices present (recorded) or possibly present (first/last-seen overlap) during [from_ts, to_ts] (epoch seconds). |
| `padspan_ha/forensics_stats` | – | – | `ws_forensics.py` | Return recorder stats for the Settings UI. |
| `padspan_ha/guest_session_end` | `session` | always | `ws_guests.py` | The tag is back: the stay ends, its report is kept. |
| `padspan_ha/guest_session_forget` | `session` | always | `ws_guests.py` | Delete a finished stay now, name and report. |
| `padspan_ha/guest_session_start` | `pid`, `name`, `end_at` (optional) | always | `ws_guests.py` | Lend a guest tag: who, until when, and how the stay is watched. |
| `padspan_ha/guest_session_update` | `session`, `name` (optional), `end_at` (optional) | always | `ws_guests.py` | Changes a guest stay: its name, its end, its options. |
| `padspan_ha/guest_tag_mark` | `key` | always | `ws_guests.py` | Make a labelled device a guest tag. |
| `padspan_ha/guest_tag_unmark` | `pid` | always | `ws_guests.py` |  |
| `padspan_ha/guests_get` | – | with Enhanced security | `ws_guests.py` | The guest tags, the stays (running and kept), and the labelled devices that could become a guest tag. |
| `padspan_ha/guests_here` | – | – | `ws_guests.py` | The visitors in the house now, for the Atlas's corner list: {enabled, here: [{name, room}]}, each stay running now whose tag is here (its l… |
| `padspan_ha/ha_entities_audit` | – | – | `ws_diagnostics.py` | Return every PadSpan entity with live state, health, and automation usage. |
| `padspan_ha/house3d_clear` | `only` (optional) | always | `ws_house3d.py` |  |
| `padspan_ha/house3d_edit` | `openings` (optional), `lights` (optional), `devices` (optional), `pieces` (optional), `figures` (optional), `rooms` (optional), `floors` (optional), `heights_set` (optional), `rails_chosen` (optional) | with Enhanced security | `ws_house3d.py` | Save the 3D editor's draft: {openings, lights, devices, pieces, figures, rooms, floors}, each {key: entry to set \| None to remove}, and hei… |
| `padspan_ha/house3d_from_photo` | `target`, `photo` (optional), `kind` (optional) | with Enhanced security | `ws_house3d_photo.py` | Read one photo with the chosen AI Task (or, with no photo, say which AI Task would). |
| `padspan_ha/house3d_get` | – | – | `ws_house3d.py` |  |
| `padspan_ha/house3d_import_preview` | `sh3d_base64`, `format` (optional) | – | `ws_house3d_import.py` | A .sh3d's doors, windows and furniture (or a RoomPlan scan's doors, windows, openings, furniture and stairs) as candidates. |
| `padspan_ha/house3d_library_get` | `library_id`, `placed` (optional) | – | `ws_house3d_library.py` | One piece; with placed, the library counts the placing (anonymous +1). |
| `padspan_ha/house3d_library_report` | `library_id`, `reason` | with Enhanced security | `ws_house3d_library.py` |  |
| `padspan_ha/house3d_library_search` | `text` (optional), `filters` (optional), `sort` (optional), `offset` (optional), `limit` (optional) | – | `ws_house3d_library.py` |  |
| `padspan_ha/house3d_library_share` | `recipe`, `submission_id` (optional) | with Enhanced security | `ws_house3d_library.py` | Share a piece's recipe and details sheet (nothing else of the piece), or send new details for one this house shared. |
| `padspan_ha/house3d_library_withdraw` | – | always | `ws_house3d_library.py` | Take every piece this house shared out of the library: {withdrawn, left}. |
| `padspan_ha/house3d_robot_floors` | `stills` (optional) | with Enhanced security | `robot_floors.py` | The linked robovac's floors, offered, in two steps; stores nothing. |
| `padspan_ha/house3d_stairs_plans` | – | with Enhanced security | `ws_house3d_stairs.py` | The placed floor plans there are to read: [{map_id, name, floor_id}], and whether the AI Task runs on this home's own computer (local: True… |
| `padspan_ha/house3d_stairs_read` | `map_id` | with Enhanced security | `ws_house3d_stairs.py` | One floor plan's stairs, read by the chosen AI Task. |
| `padspan_ha/house3d_terms_accept` | `version` | with Enhanced security | `ws_house3d_library.py` | Accept the library's terms (the version the screen showed). |
| `padspan_ha/house_rev` | – | – | `house_rev.py` | Subscription: the house's revision now, then after every save of the house. |
| `padspan_ha/insights_get` | `days` (optional) | – | `websocket.py` | Aggregate TracebackStore frames into time-in-room / entries / occupancy. |
| `padspan_ha/install_base` | `fresh` (optional) | always | `ws_telemetry.py` | The install-base dashboard: what every opted-in report adds up to, plus the update-check ping count for the installs that did not opt in. |
| `padspan_ha/integration_reload` | – | always | `websocket.py` | Reload the PadSpan HA config entry. |
| `padspan_ha/irk_add` | `name`, `irk_hex`, `force` (optional), `via` (optional), `device_id` (optional), `follow` (optional), `tie` (optional) | always | `ws_irk.py` | Add an IRK directly via PadSpan settings (no private_ble_device integration needed). |
| `padspan_ha/irk_auto_detect` | – | always | `ws_irk.py` | Scan system Bluetooth bonds and live BLE cache to find IRKs automatically. |
| `padspan_ha/irk_offer` | `irk_hex`, `name_hint` (optional), `source`, `reader_name` (optional) | always | `ws_key_reader.py` | The iPhone key reader offers the key of a phone that just paired with it, accepted only while PadSpan waits for one (key_reader_arm): read as irk_validate reads a key, kept in memory 30 minutes (ten at most). Answers {offer_id, matched_count, verified, already_saved_as?}, never the key. |
| `padspan_ha/irk_offer_discard` | `offer_id` | always | `ws_key_reader.py` | Drop an offered key, its key with it. |
| `padspan_ha/irk_offer_save` | `offer_id`, `name`, `person_entity_id` (optional), `new_person_name` (optional), `follow` (optional), `device_id` (optional) | always | `ws_key_reader.py` | Saves an offered key as the key reader's steps save one (a backup of the settings first, irk_add, its name, the person picked; a key PadSpan already has is named again, not added): with `new_person_name`, makes that Home Assistant person; the person gets the key's tracker, now or once its phone is heard. Answers {saved_as, padspan_id, person_entity_id, verified, already, tracker, could_not}. |
| `padspan_ha/irk_offer_text` | `text` | always | `ws_key_reader.py` | Offers a pasted key, no waiting needed: 32 hex characters as written, base64 byte-reversed as Home Assistant reads it, or everything from the password box of the Mac's Keychain entry (its Remote IRK). Answers as irk_offer does: {offer_id, matched_count, verified, already_saved_as?}, or `invalid` / `not_an_irk`; never the key. |
| `padspan_ha/irk_remove` | `irk_hex` | always | `ws_irk.py` | Remove a PadSpan-managed IRK and reload the resolver. |
| `padspan_ha/irk_validate` | `irk_hex` | always | `ws_irk.py` | Test an IRK against all currently-visible BLE RPAs. |
| `padspan_ha/key_reader_arm` | `minutes` (optional), `board_id` (optional) | always | `ws_key_reader.py` | **Add a phone**: PadSpan waits 1 to 30 minutes (10) for a phone to pair with the key reader, and fires `padspan_key_reader`. With `board_id` (an irk-capture ESP32 from key_reader_state's boards), PadSpan readies that board in the background (BLE Profile to Heart Sensor, advertising on, a new identity), offers each key it captures, and on disarm puts back what it changed; refused with `board_offline`, `not_found` or, while Home Assistant stops, `stopping`. Answers {armed_until, board?}. |
| `padspan_ha/key_reader_disarm` | – | always | `ws_key_reader.py` | Stop waiting for a phone. |
| `padspan_ha/key_reader_hello` | `reader_name`, `version`, `profile_ok`, `profile_expires` (optional) | always | `ws_key_reader.py` | A key reader says it is there (its Mac's service, every minute), with whether its iPhone's Bluetooth logging profile is on and when it ends. |
| `padspan_ha/key_reader_state` | – | always | `ws_key_reader.py` | Whether PadSpan waits for a phone, the key readers heard from in the last 3 minutes, the irk-capture boards in Home Assistant ({board_id, name, ble_name, online, status, profile, advertising, preparing, offline_since, problem, result}; preparing until the board shows its new name after each new identity; result, for the board armed, what came of the last phone: {kind: captured, no_irk, failed or reconnected, at, ble_name: the name the phone saw}, kept until the next phone connects, the next arming or disarm), and the offered keys by offer_id, each with its source (irk_capture, pasted, iphone_reader) and board_id (never a key). |
| `padspan_ha/label_link_answer` | `key`, `address`, `same` | with Enhanced security | `ws_objects.py` | "This looks like <label>: same device?" answered (label_follow.py). |
| `padspan_ha/label_link_hint_off` | `key` | with Enhanced security | `ws_objects.py` | The pointer to a device's IRK, dismissed for good. |
| `padspan_ha/label_link_undo` | `key` | with Enhanced security | `ws_objects.py` | One click removes a link: the name goes back to the device's first address. |
| `padspan_ha/licence_homes` | `op` (optional), `home_id` (optional), `label` (optional) | always | `ws_forensics.py` | The licence key's homes, from the licence server: list them, remove one (it frees its place), or name this one. |
| `padspan_ha/lights_follow_get` | – | – | `lights_follow.py` | Lights follow people: the switch, each room's lights and options and who is in it now, and the people. |
| `padspan_ha/live_snapshot` | `slim` (optional), `fresh` (optional) | – | `snapshot_builder.py` | Return the full live snapshot to the panel, enriched with presence + calibration data. |
| `padspan_ha/location_health` | `history` (optional) | always | `ws_diagnostics.py` | How often PadSpan was right this week, by things whose spot is known, and at most one thing to do about it. |
| `padspan_ha/logs_get` | `level` (optional), `limit` (optional) | with Enhanced security | `websocket.py` | Return recent PadSpan log entries from the in-memory ring buffer. |
| `padspan_ha/lost_and_found_forget` | `key` | with Enhanced security | `websocket.py` | Explicitly clear one object's lost-and-found record. |
| `padspan_ha/lost_and_found_get` | – | – | `websocket.py` | Return every object's last-confirmed room + when — persisted, never reset to Unknown (see lost_and_found_store.py's own header). |
| `padspan_ha/maps_blank_create` | `floor_id`, `across`, `down`, `name` (optional) | always | `ws_maps.py` | {ok, map} or {ok: false, message}: nothing is written unless both lengths read. |
| `padspan_ha/maps_delete` | `map_id` | always | `ws_maps.py` | Delete a map and scrub every OTHER store's reference to it. |
| `padspan_ha/maps_delete_migrate` | `map_id`, `target_map_id`, `extend_canvas` (optional) | always | `ws_maps.py` | Delete a map after migrating its data (receivers, beacons, room_bounds, calibration) to a target map on the same z-level. |
| `padspan_ha/maps_fit_suggest` | `map_id`, `ref_map_id` | always | `ws_maps.py` | Where this plan would sit over the Reference plan's floor, from the rooms traced on it (roomplan_import. |
| `padspan_ha/maps_image_urls` | – | – | `ws_maps.py` | Fresh signed image links only — the panel's keep-alive for them. |
| `padspan_ha/maps_list` | – | – | `ws_maps.py` | Return all maps. |
| `padspan_ha/maps_replace_image` | `map_id`, `width`, `height`, `png_base64`, `crop` (optional), `pixel_op` (optional) | always | `ws_maps.py` | Replace the stored PNG for an existing map and renormalize coordinates. |
| `padspan_ha/maps_revert_extend` | `map_id` | always | `ws_maps.py` | Revert a canvas extension on a map (undo the image padding + coord shift). |
| `padspan_ha/maps_scale_measure` | `map_id`, `measures` (optional), `save` (optional), `not_to_scale` (optional) | always | `ws_maps.py` | What the lengths make of the plan (writes nothing), or with `save` the plan's scale from them. |
| `padspan_ha/maps_scale_nudge_end` | `map_id` | always | `ws_maps.py` | "Later" on "Set this plan's scale now": it ends for this plan, for good. |
| `padspan_ha/maps_scan_create` | `floor_id`, `file_base64`, `name` (optional), `across` (optional), `level` (optional), `room` (optional), `rooms` (optional), `ask_room` (optional), `ask_unit` (optional), `unit_fix` (optional) | always | `ws_maps.py` | {ok, map, rooms, heights_m, warnings, file, skipped, scale[, arkit]} or {ok: false, code, message[, levels]}: nothing is written unless the… |
| `padspan_ha/maps_starter_house` | `dry_run` (optional), `floor_id` (optional), `no_floor_to` (optional), `label` (optional) | always | `ws_maps.py` | {ok, floors, skipped, no_floor, choices} (and, made: maps, rooms); {ok: false, code: "nothing"} when there is nothing to make. |
| `padspan_ha/maps_update` | `map_id`, `receivers` (optional), `calibration` (optional), `notes` (optional), `floor_id` (optional), `room_bounds` (optional), `stack` (optional), `beacons` (optional), `lights` (optional) | with Enhanced security | `ws_maps.py` | Update map metadata: receivers, beacons, room_bounds, calibration, stack, notes. |
| `padspan_ha/maps_upload` | `name`, `filename`, `mime`, `width`, `height`, `png_base64`, `floor_id` (optional), `allow_no_image` (optional), `scale_nudge` (optional), `kind` (optional) | always | `ws_maps.py` | Upload a new floor plan image and create a map entry. |
| `padspan_ha/model_get` | – | – | `websocket.py` | Return floors from HA floor registry, areas from HA area registry, and per-room metadata. |
| `padspan_ha/model_update` | `floors` (optional), `room_meta` (optional) | with Enhanced security | `websocket.py` | Update room_meta (color, floor assignment). |
| `padspan_ha/motion_reconnects` | – | – | `motion_reconnects.py` | Subscription: {entity_id: {"at", "last_changed"}} now, then on every change. |
| `padspan_ha/movement_history_get` | `device` (optional), `limit` (optional) | – | `websocket.py` | Return recent movement history entries. |
| `padspan_ha/my_apple_devices` | – | – | `ws_companion.py` | The signed-in user's own iPhones and iPads, from the Companion app registrations they made (each mobile_app entry holds the user_id that re… |
| `padspan_ha/notify_services_list` | `email` (optional) | – | `ws_notify.py` | Discover all available HA notification services/entities. |
| `padspan_ha/notify_test` | `recipients` (optional), `email` (optional), `service` (optional), `key` (optional), `addr` (optional), `places_state` (optional) | with Enhanced security | `ws_notify.py` | Send a test notification exactly as a Follow alert is sent (presence_coordinator.async_send_follow_alert): to each recipient the form shows… |
| `padspan_ha/object_evict` | `key` | always | `ws_calibration.py` | Evict a single object from the coordinator's smoothed state cache. |
| `padspan_ha/object_label_delete` | `address` | with Enhanced security | `ws_objects.py` | Remove the user label for a BLE MAC address. |
| `padspan_ha/object_label_list` | – | – | `ws_objects.py` | Return all stored object labels from ObjectStore + DeviceRegistry. |
| `padspan_ha/object_label_set` | `address`, `label` | with Enhanced security | `ws_objects.py` | Assign a user label to a BLE object (MAC, ibeacon key, or canonical_id). |
| `padspan_ha/objects_clear_history` | – | with Enhanced security | `ws_objects.py` | Purge untagged/unfollowed objects from the 7-day history cache. |
| `padspan_ha/objects_held` | – | – | `snapshot_builder.py` | The strangers a big crowd's live update leaves out (held_objects), for the screens that list them, when opened (views/held_objects.js). |
| `padspan_ha/occupancy_estimate` | – | – | `ws_occupancy.py` | WS wrapper for occupancy estimation. |
| `padspan_ha/occupancy_scale_clear` | – | with Enhanced security | `ws_occupancy.py` | Each phone or watch heard stands for the default number of people again (visitor_log.SCALE): no count recorded so far scales the count, kep… |
| `padspan_ha/occupancy_train` | `actual_count`, `room` (optional), `came` (optional) | with Enhanced security | `ws_occupancy.py` | Record an actual headcount beside what the estimator said at the time: how many are here now, or (came, the whole house) how many came in a… |
| `padspan_ha/parked_things` | – | – | `ws_devices.py` | Parked things outside (positioning_parked_outside): the house's own Bluetooth devices that may be chosen as parked things (parked_things.ho… |
| `padspan_ha/plan_ai_cancel` | `session` | always | `ws_plan_ai.py` |  |
| `padspan_ha/plan_ai_commit` | `session`, `rev`, `items` | always | `ws_plan_ai.py` | Keep suggestions: items [{sug_id, v: new\|correction, final (the draft's piece), rail: {side, style} (a railing), target (a stair it was nam… |
| `padspan_ha/plan_ai_plans` | – | always | `ws_plan_ai.py` |  |
| `padspan_ha/plan_ai_reject_forget` | `key` | always | `ws_plan_ai.py` | Un-ignore: the reject goes (a failure taken back, counted apart), and a suggestion it had marked wrong, in any kept session, is queued agai… |
| `padspan_ha/plan_ai_rejects_get` | – | always | `ws_plan_ai.py` |  |
| `padspan_ha/plan_ai_sessions_get` | – | always | `ws_plan_ai.py` |  |
| `padspan_ha/plan_ai_start` | `map_ids`, `kinds` (optional), `fixtures` (optional) | always | `ws_plan_ai.py` | Start one session over the ticked plans, read by the AI Task, or by the backup when it is away, as ask_ai always does. |
| `padspan_ha/plan_ai_status` | `session` (optional) | always | `ws_plan_ai.py` | The session, after the checks: on one that is not running, a changed plan or a changed target marks its suggestions stale. |
| `padspan_ha/plan_ai_undo` | `batch_id` | always | `ws_plan_ai.py` |  |
| `padspan_ha/plan_ai_verdict` | `session`, `rev`, `sug_id`, `v`, `why` (optional) | always | `ws_plan_ai.py` | Right (it looks right: stored and counted, nothing else), failure (one reason; a reject is remembered with it, and a stair's railing hint l… |
| `padspan_ha/plan_build_answer` | `session`, `question_id`, `answer` | always | `ws_plan_ai.py` | The little help (design 3.5): the answer reruns the local steps only, no new read, and only for the plan it is about. |
| `padspan_ha/plan_build_cancel` | `session`, `via` (optional) | always | `ws_plan_ai.py` |  |
| `padspan_ha/plan_build_commit` | `session`, `rev`, `items`, `group` (optional) | always | `ws_plan_ai.py` | Save accepted items (design 3.8): one at a time, or `group` for items that shift nothing drawn on their plans (form q8). |
| `padspan_ha/plan_build_info` | `via` (optional) | always | `ws_plan_ai.py` | Whether the line-up can be offered here (design 1): the unlock, the switch and the effective rule, the floors with their plans, this house'… |
| `padspan_ha/plan_build_refile` | `session`, `rev`, `map_id`, `to_floor_id` | always | `ws_plan_ai.py` | "This plan isn't Basement?" (design 2, by hand): the same refile item a suggestion makes, under the same rules, accepted and saved like any… |
| `padspan_ha/plan_build_resume` | `session` | always | `ws_plan_ai.py` | A session that stopped short reads the rest (design 8, 14). |
| `padspan_ha/plan_build_rooms_check` | `session`, `items` | always | `ws_plan_ai.py` | The rooms gate for these ticks, before Save (design 5): the room score on this floor's calibration spots, now and with them. |
| `padspan_ha/plan_build_rooms_commit` | `session`, `rev`, `items`, `finals` (optional), `via` (optional), `ha_areas` (optional) | always | `ws_plan_ai.py` | Accept all for this floor: the ticked items in ONE save (design 5). |
| `padspan_ha/plan_build_rooms_edit` | `session`, `rev`, `op`, `parts` (optional), `merge` (optional), `space` (optional), `name` (optional), `room` (optional), `read` (optional), `ticked` (optional), `ha` (optional), `draft` (optional), `via` (optional) | always | `ws_plan_ai.py` | The person's edit of the proposal (design 5): merge rooms and spaces into one, separate a merge, name a space as a new room (or leave it ou… |
| `padspan_ha/plan_build_rooms_read_again` | `session`, `rev`, `room`, `via` (optional) | always | `ws_plan_ai.py` | Reads the plans once more for a room the reads disagreed on; two reads out of three decide it. |
| `padspan_ha/plan_build_rooms_resume` | `session`, `via` (optional) | always | `ws_plan_ai.py` | A rooms session that stopped short reads the rest. |
| `padspan_ha/plan_build_rooms_start` | `floor_id`, `map_ids` (optional), `via` (optional) | always | `ws_plan_ai.py` | One floor's rooms read (design 5): only its lined-up plans, two reads each. |
| `padspan_ha/plan_build_rooms_status` | `session` (optional), `via` (optional), `reproject` (optional), `map_id` (optional) | always | `ws_plan_ai.py` | A rooms session (by id, or the newest) with its proposal, and the names a new room may take. |
| `padspan_ha/plan_build_rooms_undo` | `session`, `via` (optional) | always | `ws_plan_ai.py` | Undo a rooms session; allowed under the master switch whatever the AI Task (form q3), and always for the helper's. |
| `padspan_ha/plan_build_scale_preview` | `map_id`, `measures` (optional), `replace` (optional), `source` (optional), `via` (optional) | always | `ws_plan_ai.py` | What the measurement screen says while the person types (the length understood, the plan's size): worked out here, as the save will. |
| `padspan_ha/plan_build_scale_save` | `map_id`, `sig`, `floor_id` (optional), `measures`, `source` (optional), `session` (optional), `replace` (optional), `via` (optional) | always | `ws_plan_ai.py` | The plan's first scale from the person's measurement (design E.3). |
| `padspan_ha/plan_build_scale_start` | `map_id`, `again` (optional), `held_only` (optional), `recheck` (optional), `via` (optional) | always | `ws_plan_ai.py` | Claude reads a printed dimension off a plan with no scale (piece 4; design E.1): Read A, then one dimension an axis. |
| `padspan_ha/plan_build_scale_status` | `session` (optional), `via` (optional) | always | `ws_plan_ai.py` | A scale read (by id, or the newest): where it is and what it found. |
| `padspan_ha/plan_build_scale_undo` | `map_id` (optional), `via` (optional) | always | `ws_plan_ai.py` | Takes back the helper's scale, while nothing measured in metres has been added since. |
| `padspan_ha/plan_build_start` | `floor_id`, `map_ids` (optional) | always | `ws_plan_ai.py` | One floor's line-up (design 3.1's preconditions; one AI job per house, one a minute, ten a day). |
| `padspan_ha/plan_build_status` | `session` (optional) | always | `ws_plan_ai.py` | A line-up (by id, or the newest), its plans' and items' signatures checked: an item whose plan moved or changed since is stale. |
| `padspan_ha/plan_build_undo` | `session` | always | `ws_plan_ai.py` | Undo a whole line-up session (design 3.8). |
| `padspan_ha/plan_build_verdict` | `session`, `rev`, `item_id`, `v`, `why` (optional) | always | `ws_plan_ai.py` | Not now, Wrong (one reason) or back: written at the click; they describe the AI, not the house (design 4). |
| `padspan_ha/plan_carry_apply` | `map_id`, `kinds` | always | `plan_carry.py` |  |
| `padspan_ha/plan_carry_dismiss` | `map_id` | always | `plan_carry.py` | They are right where they are: the plan is no longer listed, and nothing is moved. |
| `padspan_ha/plan_carry_list` | – | always | `plan_carry.py` |  |
| `padspan_ha/positioning_diag` | – | – | `ws_diagnostics.py` | Return detailed positioning diagnostics for all labelled devices. |
| `padspan_ha/power_team_sleep` | `entity_id`, `minutes` (optional), `end` (optional) | – | `power_team.py` | The card's "Sleep in 30 min": the team fades to Sleep over the minutes, then goes off (or stays). |
| `padspan_ha/power_teams_get` | – | – | `power_team.py` | The power teams. |
| `padspan_ha/power_teams_set` | `teams` | always | `power_team.py` | Saves the power teams. |
| `padspan_ha/preset_delete` | `kind`, `name` | with Enhanced security | `ws_settings.py` | Deletes one Whole house preset or one look by name from the list as it is stored now. |
| `padspan_ha/preset_save` | `kind`, `name`, `entities` (optional), `values` (optional), `replace` (optional) | with Enhanced security | `ws_settings.py` | Saves one Whole house preset or one look by name into the list as it is stored now. |
| `padspan_ha/private_ble_add_irk` | `irk`, `name` (optional) | always | `ws_irk.py` | Add a Private BLE Device IRK via PadSpan UI (creates HA config entry). |
| `padspan_ha/private_ble_delete_irk` | `entry_id` | always | `ws_irk.py` | Delete a Private BLE Device config entry by entry_id. |
| `padspan_ha/private_ble_status` | – | – | `ws_irk.py` | Return Private BLE Device resolver status for the UI setup wizard. |
| `padspan_ha/pro_invite_claim` | `email` | always | `pro_invite.py` | Claim the open invite: a one-year PadSpan Pro key for this email, stored in the same fields a bought key uses (one gate, licence.py). |
| `padspan_ha/pro_invite_decline` | – | always | `pro_invite.py` | No thanks: final. |
| `padspan_ha/propagation_health` | – | – | `ws_diagnostics.py` | Compute comprehensive propagation model health analysis. |
| `padspan_ha/quiet_errors` | – | always | `ws_diagnostics.py` | Errors PadSpan handled quietly since Home Assistant started (quiet_errors.py): each site that fired, its count, and its last error with the… |
| `padspan_ha/radar_add` | `radar` | always | `ws_subzones.py` | Place a distance radar on its floor: its spot, and optionally its sensors and facing. |
| `padspan_ha/radar_remove` | `radar_id` | always | `ws_subzones.py` | Take a radar off the plan. |
| `padspan_ha/radar_update` | `radar_id`, `radar` | always | `ws_subzones.py` | The whole radar, changed fields merged over what is stored. |
| `padspan_ha/radio_area_set` | `device_id` (optional), `source` (optional), `area_name` (optional) | – | `ws_radios.py` | Assign a BLE scanner to an HA area. |
| `padspan_ha/radio_audit` | – | – | `ws_radios.py` | Cross-reference BLE radios with ESPHome devices and fabric scanners. |
| `padspan_ha/radio_disabled_set` | `source`, `disabled` | with Enhanced security | `ws_radios.py` | Mark or unmark a BLE radio as 'disabled' (intentionally excluded from location math). |
| `padspan_ha/radio_lost_set` | `source`, `lost` | with Enhanced security | `ws_radios.py` | Mark or unmark a BLE radio as 'lost' (excluded from location math). |
| `padspan_ha/radio_reset` | `source` | always | `ws_radios.py` | Clears everything PadSpan holds about one receiver, for a receiver replaced or moved. |
| `padspan_ha/receivers_to_rooms` | `undo` (optional), `dry_run` (optional) | always | `ws_fabric.py` | Every live receiver with a room that has an outline, and no position yet, put inside its room: one backup of the fabric, then one write thr… |
| `padspan_ha/ripple_links` | – | – | `ripple.py` | Ripple's links as the Atlas draws them: each pair of switches, where its two ends are on the map and the rooms its line crosses. |
| `padspan_ha/robot_area_map` | `robot` (optional), `ties`, `confirm` (optional) | always | `ws_robot_areas.py` | Ties the robovac's rooms to the Home Assistant areas the robovac card proposed, once someone confirms them there. |
| `padspan_ha/robot_beacon_earlier` | `robot` (optional), `outing` (optional) | always | `ws_robot_beacon.py` | Earlier cleans judged again by today's rules: the ones with calibration points to give, or one's points added (robot_beacon.async_earlier). |
| `padspan_ha/robot_beacon_export` | `robot` (optional), `month` (optional), `offset` (optional), `limit` (optional) | always | `ws_robot_beacon.py` | The readings, a month at a time, within capture_store's page cap. |
| `padspan_ha/robot_beacon_results` | `robot` (optional), `floor_id` (optional) | always | `ws_robot_beacon.py` | The scoreboard "The robovac's tag at rest" and the results map (robot_beacon_score.results). |
| `padspan_ha/robot_beacon_set` | `robot` (optional), `on` (optional), `outside` (optional), `mop` (optional), `small_rooms` (optional) | always | `ws_robot_beacon.py` | The program's switches. |
| `padspan_ha/robot_beacon_signal` | `robot` (optional), `outing` (optional), `seconds` (optional) | always | `ws_robot_beacon.py` | Every signal of a clean with where the robovac was (robot_signal.py): one clean's file by its outing, else the last seconds of the one goin… |
| `padspan_ha/robot_beacon_undo` | `robot` (optional), `outing` | always | `ws_robot_beacon.py` | One clean's calibration points taken out: exactly those labelled as its own (robot_beacon.async_undo_points). |
| `padspan_ha/robot_fleet` | `choices` (optional) | – | `ws_robot_fleet.py` | The house's robovacs, robovac 1 first; choices (an administrator's): Home Assistant's vacuums to add. |
| `padspan_ha/robot_fleet_add` | `entity_id` (optional), `url` (optional) | always | `ws_robot_fleet.py` | Add a robovac: one of Home Assistant's vacuums, or a Valetudo address. |
| `padspan_ha/robot_fleet_remove` | `robot` | always | `ws_robot_fleet.py` | Remove an added robovac (robovac 1 stays: unlinking it is its own card's). |
| `padspan_ha/robot_setup` | `robot` (optional), `action`, `names` (optional), `splits` (optional), `merges` (optional), `index` (optional), `floor_id` (optional) | always | `ws_robot_setup.py` | One setup step on the robovac picked in Home Assistant: map this floor, line its saved map up with the floor (or link, undo, make the floor… |
| `padspan_ha/robot_tighten_rollback` | `robot` (optional) | always | `ws_robot_tighten.py` | The corrections before the active ones back in use. |
| `padspan_ha/robot_tighten_set` | `robot` (optional), `tighten` (optional), `room_floor` (optional) | always | `ws_robot_tighten.py` | The two switches. |
| `padspan_ha/robot_tighten_status` | `robot` (optional) | always | `ws_robot_tighten.py` | What the corrections are and do: read only. |
| `padspan_ha/robot_tighten_undo` | `robot` (optional) | always | `ws_robot_tighten.py` | Undo: both switches off and every correction archived (kept, never deleted). |
| `padspan_ha/robot_vacuum_atlas` | `robot` (optional) | – | `ws_robot_atlas.py` | The Atlas's robovac card: any logged-in user, as Home Assistant's own vacuum state is. |
| `padspan_ha/robot_vacuum_clean` | `robot` (optional), `action`, `preset_id` (optional), `room_ids` (optional), `confirm` (optional), `ok_areas` (optional), `mode_picked` (optional) | – | `ws_robot_atlas.py` | Start a preset (with the screen's confirm), Pause or Dock: any logged-in user, as Home Assistant's own vacuum controls are. |
| `padspan_ha/robot_wifi_readings` | `robot` (optional) | always | `ws_vacuum.py` | The robovac's Wi-Fi at each room location run spot and while it cleans, for other integrations (version 1). |
| `padspan_ha/room_connections_get` | – | – | `room_connections.py` | The house's room connections as they would be stored now; writes nothing. |
| `padspan_ha/room_connections_set` | `do`, `link` (optional), `a` (optional), `b` (optional), `kind` (optional), `enabled` (optional) | with Enhanced security | `room_connections.py` | A change to one room connection: one added, turned on or off, given another kind, removed or handed back to what is worked out (merged with… |
| `padspan_ha/room_height_set` | `room`, `height_m` (optional), `floor_raise_m` (optional), `surface` (optional), `space` (optional) | with Enhanced security | `websocket.py` | Set one room's own height (room_meta[room].height_m) for Live Aboard: a double-height living room, a hall under a mezzanine, on a floor tha… |
| `padspan_ha/room_tag_purge_missing` | – | with Enhanced security | `ws_follow.py` | Remove entity_ids from room_tag_map that have no current HA state (phantom/sample entities). |
| `padspan_ha/room_tags` | – | – | `ws_follow.py` | Return the room→object map used by the UI. |
| `padspan_ha/rooms_adjust` | `floor_id`, `rooms`, `keep` (optional), `dry_run` (optional) | always | `plan_carry.py` | Save rooms adjusted in Mapping, and move what stands in each with it (rooms_adjust); `dry_run`: say what would. |
| `padspan_ha/rooms_overlap` | `rooms` | – | `setup_checks.py` | Which rooms are drawn over each other, for Mapping's Edit and Layout. |
| `padspan_ha/scan_arkit` | `map_id` | always | `lidar_walk.py` | A room scan's arkit as its placement stands now, the block maps_scan_create answers (scan_history.arkit), so the app's AR view reads it aga… |
| `padspan_ha/scan_correct_apply` | `scan_id`, `map_id`, `room` (optional), `outline` (optional), `across` (optional), `down` (optional), `turn` (optional), `hand` (optional), `accept_warning` (optional), `leave_out` (optional), `leave_plans` (optional), `turns` (optional), `lay` (optional) | always | `scan_correct.py` | Correct the plan from the room scan, after a backup; everything on it stays on its spot of the picture. |
| `padspan_ha/scan_correct_hide_note` | `map_id` | always | `scan_correct.py` | Hide a plan's "This plan's size looks wrong" note for good (on the plan's own record, as Later ends its scale nudge). |
| `padspan_ha/scan_correct_preview` | `scan_id`, `map_id` (optional), `room` (optional), `outline` (optional), `across` (optional), `down` (optional), `turn` (optional), `hand` (optional), `leave_out` (optional), `leave_plans` (optional), `turns` (optional), `lay` (optional) | always | `scan_correct.py` | What correcting a plan from this room scan would do: the room it is of, how far off the plan is, what moves. |
| `padspan_ha/scan_correct_undo` | `map_id` | always | `scan_correct.py` | Put back everything the plan's last correction from a room scan changed. |
| `padspan_ha/scan_history` | – | always | `scan_history.py` | Every room scan's record as its Library row shows it: when it came, from what, the plans corrected from it, and the older scan it is a new… |
| `padspan_ha/scan_lofts_keep` | `map_id`, `loft`, `name` (optional) | always | `scan_lofts.py` | Keep a loft from a room scan, after a backup: its room on the floor at its height, its open edges, the room below's height. |
| `padspan_ha/scan_lofts_not` | `map_id`, `loft` | always | `scan_lofts.py` | Set a loft a room scan suggested aside (Not a loft): nothing in the house changes. |
| `padspan_ha/scan_lofts_preview` | `map_id`, `bases` (optional) | always | `scan_lofts.py` | The lofts found in a room scan and what Keep would do with each: the floor it goes on and its room, or why not. |
| `padspan_ha/scan_lofts_undo` | `map_id`, `loft` | always | `scan_lofts.py` | Undo a loft's Keep (what it wrote, while still as it left it) or its Not a loft. |
| `padspan_ha/scan_place_change` | `map_id`, `key`, `answer` | always | `scan_history.py` | Answer a change a later scan shows (a wall moved, stairs found elsewhere; furniture is never asked about): take the later one, keep what th… |
| `padspan_ha/scan_place_drop` | `map_id`, `scan`, `drop` | always | `scan_history.py` | Leave one scan's contribution out of its place's model, or put it back (a backup first): the house is not changed. |
| `padspan_ha/scan_place_replace` | `map_id`, `shown` (optional) | always | `scan_history.py` | Place a scan's place over every room it covers, as its card suggests (a backup first, Undo after): every scan of it that lines up moves tog… |
| `padspan_ha/scan_place_replace_undo` | `map_id`, `shown` (optional) | always | `scan_history.py` | Undo a scan's place's last re-place (by itself or pressed), a backup first: every scan put back while each still stands as the re-place lef… |
| `padspan_ha/scan_rescan_keep` | `map_id`, `room` | always | `scan_history.py` | Keep a room as drawn against a new scan of it: nothing in the house changes. |
| `padspan_ha/scan_rescan_preview` | `map_id` | always | `scan_history.py` | The place a scan belongs to, every scan of it built on the ones before in the house's frame: its scans and what each added, the changes wai… |
| `padspan_ha/scan_rescan_take` | `map_id`, `room`, `shown` (optional), `accept_turn` (optional), `turn_deg` (optional) | always | `scan_history.py` | Take the outline a room's scans show together, after a backup; the new scan laid where it lines up with the place (a large turn asked first… |
| `padspan_ha/scan_rescan_undo` | `map_id`, `room` | always | `scan_history.py` | Undo a room's answer to a new scan: a take put back while still as it left it, a Keep as drawn asked again. |
| `padspan_ha/scan_stairs_keep` | `map_id`, `stairs` | always | `scan_stairs.py` | Keep stairs a room scan shows as a stairs piece of the 3D house, after a backup. |
| `padspan_ha/scan_stairs_not` | `map_id`, `stairs` | always | `scan_stairs.py` | Set stairs a room scan suggested aside (Not stairs): nothing in the house changes. |
| `padspan_ha/scan_stairs_preview` | `map_id` | always | `scan_stairs.py` | The stairs a room scan shows and where Keep would put each in the 3D house, or why not. |
| `padspan_ha/scan_stairs_undo` | `map_id`, `stairs` | always | `scan_stairs.py` | Undo a Keep of a scan's stairs (the piece taken away while still as it was left) or its Not stairs. |
| `padspan_ha/scanner_offset_set` | `source`, `offset_db` (optional) | with Enhanced security | `ws_radios.py` | Set (or clear) the RSSI calibration offset for a single Bluetooth scanner. |
| `padspan_ha/screens_command` | `cmd`, `screens` (optional), `name` (optional), `message` (optional) | always | `screens.py` | Settings' buttons: reload, rename one screen, or a test announcement. |
| `padspan_ha/screens_join` | `screen_id`, `name` (optional), `page` (optional), `view` (optional), `kiosk` (optional), `build` (optional), `device` (optional) | – | `screens.py` | Subscription: the page is listed until its socket closes; pushes are {"cmd": "reload" \| "announce" \| "rename", ...}. |
| `padspan_ha/screens_list` | – | always | `screens.py` |  |
| `padspan_ha/screens_update` | `screen_id`, `view` (optional), `name` (optional) | – | `screens.py` | A screen telling what it shows now, or its new name. |
| `padspan_ha/sensor_reports` | – | – | `sensor_reports.py` | Subscription: the window and when each reading counts as given, now, then every REPORT_EVERY_S when it changed. |
| `padspan_ha/settings_get` | – | – | `ws_settings.py` | PadSpan's settings, as the panel reads them. |
| `padspan_ha/settings_set` | `data_mode` (optional), `cpu_mode` (optional), `update_check_enabled` (optional), `telemetry_enabled` (optional), `telemetry_asked` (optional), `telemetry_heard` (optional), `telemetry_heard_ask` (optional), `purpose` (optional), `purpose_ask` (optional), `trial_nudge_done` (optional), `tester_nudge_done` (optional), `launch_card_done` (optional), `lifetime_card_done` (optional), `addon_sale_card_done` (optional), `boxing_day_card_done` (optional), `house3d_free_card_done` (optional), `c4local_offer_done` (optional), `trial_end_week_done` (optional), `trial_end_day_done` (optional), `trial_end_no_thanks` (optional), `tips_enabled` (optional), `tips_state` (optional), `whatsnew_seen_version` (optional), `room_change_delay_s` (optional), `away_timeout_m` (optional), `thing_away_timeout_h` (optional), `ref_power` (optional), `path_loss_exp` (optional), `kalman_q` (optional), `kalman_r` (optional), `hold_last_room_s` (optional), `room_reason_attribute` (optional), `positioning_pick_better` (optional), `positioning_unsure` (optional), `positioning_sensor_fusion` (optional), `positioning_room_floor` (optional), `positioning_innermost_room` (optional), `positioning_outdoor_rooms` (optional), `positioning_wall_materials` (optional), `positioning_stay_put` (optional), `positioning_floor_choice` (optional), `positioning_signal_map` (optional), `positioning_held_readings` (optional), `positioning_floor_loss` (optional), `positioning_heights` (optional), `positioning_stairs` (optional), `device_heights` (optional), `positioning_room_connections` (optional), `closed_doors_are_walls` (optional), `closed_doors_delay_s` (optional), `positioning_parked_outside` (optional), `parked_things` (optional), `robot_build_rugs` (optional), `robot_build_furniture` (optional), `calibration_room_walk` (optional), `assumed_device_height_m` (optional), `fabric_origin_lat` (optional), `fabric_origin_lon` (optional), `fabric_bearing_deg` (optional), `hidden_map_ids` (optional), `locate_self_key` (optional), `followed_addrs` (optional), `follow_add` (optional), `follow_remove` (optional), `health_reminder_enabled` (optional), `health_reminder_last_ts` (optional), `maps_iso_floor_gap` (optional), `maps_iso_horiz_gap` (optional), `maps_iso_focus` (optional), `overview_iso_floor_gap` (optional), `overview_iso_horiz_gap` (optional), `overview_iso_focus` (optional), `overview_iso_zoom` (optional), `lights_hidden` (optional), `atlas_emergency_button` (optional), `atlas_live_colours` (optional), `overview_atlas` (optional), `emergency_entities` (optional), `atlas_alert_pulse` (optional), `emergency_notify` (optional), `notice_targets` (optional), `notice_fallback` (optional), `leak_sensor_choice` (optional), `atlas_reading_fresh_h` (optional), `atlas_heatmap_enabled` (optional), `atlas_audio_enabled` (optional), `atlas_shades_enabled` (optional), `atlas_thermostats_enabled` (optional), `energy_enabled` (optional), `atlas_energy_enabled` (optional), `energy_empty_after_min` (optional), `energy_always_on` (optional), `energy_spikes_enabled` (optional), `atlas_weather_enabled` (optional), `atlas_weather_rain_entity` (optional), `atlas_weather_condition_entity` (optional), `atlas_weather_warning_entity` (optional), `atlas_weather_strength` (optional), `wall_screen_in` (optional), `wall_distance_m` (optional), `wall_text_arcmin` (optional), `wall_night_dim` (optional), `wall_pixel_shift` (optional), `wall_floor_cycle_s` (optional), `wall_fully` (optional), `wall_night_low_fps` (optional), `atlas_3d_enabled` (optional), `atlas_3d_quality` (optional), `atlas_3d_people` (optional), `atlas_3d_tags` (optional), `atlas_3d_contrast` (optional), `atlas_3d_ai_task_entity` (optional), `atlas_3d_ai_task_backup_entity` (optional), `ai_photos_enabled` (optional), `ai_credit_month_usd` (optional), `ai_credit_warn_pct` (optional), `ai_stairs_enabled` (optional), `ai_plans_enabled` (optional), `ai_plan_build_enabled` (optional), `ai_map_wizard` (optional), `atlas_3d_library` (optional), `atlas_3d_weather` (optional), `atlas_3d_showcase` (optional), `atlas_3d_look` (optional), `atlas_3d_home_idle_s` (optional), `atlas_3d_carries` (optional), `atlas_3d_director` (optional), `atlas_3d_director_people` (optional), `lights_showcase` (optional), `lights_hide_untouched` (optional), `lights_hide_device_codes` (optional), `lights_show_beacons` (optional), `lights_fit_rooms` (optional), `lights_isolux` (optional), `lights_automorph_enabled` (optional), `lights_automorph_room_pct` (optional), `lights_automorph_hardness` (optional), `lights_automorph_style` (optional), `lights_automorph_subtlety` (optional), `lights_showcase_theme` (optional), `lights_showcase_presets` (optional), `whole_house_presets` (optional), `atlas_layout_v2` (optional), `atlas_layout_homes` (optional), `traceback_house_focus` (optional), `vacation_mode_enabled` (optional), `vacation_mode_intensity` (optional), `vacation_mode_dark_only` (optional), `vacation_mode_dark_offset_min` (optional), `vacation_mode_end_at` (optional), `vacation_mode_pause_home` (optional), `vacation_mode_bedtime` (optional), `vacation_mode_max_on_min` (optional), `vacation_mode_max_lights` (optional), `vacation_mode_anchors` (optional), `vacation_mode_source` (optional), `adaptive_learning_enabled` (optional), `adaptive_floor_detection` (optional), `advanced_extra_tabs` (optional), `ha_entity_tracker_enabled` (optional), `ha_entity_area_enabled` (optional), `ha_entity_distance_enabled` (optional), `ha_entity_scanner_distance_enabled` (optional), `ha_entity_occupancy_enabled` (optional), `subzones_enabled` (optional), `screens_remote_enabled` (optional), `mqtt_publish_enabled` (optional), `espresense_mqtt_enabled` (optional), `espresense_topic_prefix` (optional), `tasmota_ble_enabled` (optional), `espresense_room_map` (optional), `espresense_companion_url` (optional), `aggressive_ble_reseed` (optional), `presence_poll_interval_s` (optional), `low_power_refresh_s` (optional), `ble_reseed_interval_s` (optional), `lights_panel_enabled` (optional), `panels_admin_only` (optional), `bermuda_ignore` (optional), `ripple_enabled` (optional), `atlas_ripple_enabled` (optional), `tags_room_events_enabled` (optional), `tags_nfc_identify_enabled` (optional), `tags_phone_autolink_enabled` (optional), `quiet_mode` (optional), `units_feet` (optional), `light_theme` (optional), `day_theme` (optional), `theme_palette` (optional), `theme_follow_sun` (optional), `ui_skin` (optional), `light_shapes` (optional), `light_type_overrides` (optional), `door_opener_ids` (optional), `door_composites` (optional), `beacon_auto_calibrate` (optional), `beacon_auto_told` (optional), `overview_persistent_pins` (optional), `overview_show_walls` (optional), `overview_show_outdoor` (optional), `overview_show_trails` (optional), `object_history_days` (optional), `scanner_offsets` (optional), `excluded_scanners` (optional), `excluded_keep_off` (optional), `scanner_min_rssi` (optional), `excluded_objects` (optional), `ingest_rules` (optional), `overview_2d_mode` (optional), `positioning_algorithm` (optional), `beacon_profiling_enabled` (optional), `beacon_tune_disabled` (optional), `beacon_group_overrides` (optional), `walk_to_identify_enabled` (optional), `radio_map_enabled` (optional), `distortion_map_enabled` (optional), `roomplan_import_enabled` (optional), `vacuum_import_enabled` (optional), `phone_wizard_enabled` (optional), `iphone_irk_guide` (optional), `mac_rotation_bridging` (optional), `apple_auto_classify` (optional), `low_memory_mode` (optional), `optimize_for_scale` (optional), `guest_tags_enabled` (optional), `guest_retention_days` (optional), `yesterday_home_enabled` (optional), `yesterday_home_time` (optional), `yesterday_home_target` (optional), `yesterday_home_lines` (optional), `lights_follow_enabled` (optional), `lights_follow_rooms` (optional), `lights_follow_people` (optional), `room_audio_matches` (optional), `room_audio_ha_speakers` (optional), `room_audio_matched` (optional), `room_audio_speakers` (optional), `room_audio_sources` (optional), `room_audio_limits` (optional), `tell_enabled` (optional), `tell_tts_entity` (optional), `tell_quiet` (optional), `enhanced_security` (optional), `enhanced_security_ask` (optional), `forensics_enabled` (optional), `license_tier_override` (optional), `bright_reveal_presence` (optional), `forensics_retention_days` (optional), `rssi_capture_enabled` (optional), `rssi_capture_retention_days` (optional), `ble_max_age_s` (optional), `occupancy_hybrid_enabled` (optional), `visitors_24h_enabled` (optional), `occupancy_cluster_threshold` (optional), `occupancy_multiplier` (optional), `occupancy_dwell_min` (optional), `distance_stationary_devices` (optional), `onboarding_completed` (optional), `accuracy_tips_hidden` (optional), `setup_progress` (optional), `heatmap_gain` (optional), `heatmap_contrast` (optional), `distortion_intensity` (optional), `heatmap_source` (optional), `padspan_automations` (optional) | with Enhanced security | `ws_settings.py` | Persist one or more settings changes. |
| `padspan_ha/setup_phones` | – | – | `setup_checks.py` | Setup's "Track your phone or watch" step: the phones and watches PadSpan follows as someone's (phones_tracked), {phones: [{name, how}]}. |
| `padspan_ha/setup_tips` | – | – | `setup_checks.py` | The accuracy tips for the Overview: {tips: [ids that apply and are not hidden]}. |
| `padspan_ha/status` | – | – | `websocket.py` | Return the coordinator's current state dict for the Manage → Health tab. |
| `padspan_ha/store_backup_create` | `note` (optional) | always | `ws_backup.py` | Create a full backup snapshot of all PadSpan persistent stores + map images. |
| `padspan_ha/store_backup_delete` | `backup_id` | always | `ws_backup.py` | Delete a specific backup. |
| `padspan_ha/store_backup_list` | – | always | `ws_backup.py` | List all available backups. |
| `padspan_ha/store_backup_restore` | `backup_id`, `store_keys` (optional), `restore_map_images` (optional) | always | `ws_backup.py` | Restore selected stores from a backup snapshot. |
| `padspan_ha/subzone_add` | `zone` | always | `ws_subzones.py` | Adds a sub-zone. |
| `padspan_ha/subzone_from_piece` | `piece_id`, `name` (optional) | always | `ws_subzones.py` |  |
| `padspan_ha/subzone_remove` | `zone_id` | always | `ws_subzones.py` | Removes a sub-zone. |
| `padspan_ha/subzone_update` | `zone_id`, `zone` | always | `ws_subzones.py` | The whole sub-zone, changed fields merged over what is stored. |
| `padspan_ha/subzones_list` | – | – | `ws_subzones.py` | Every sub-zone. |
| `padspan_ha/suspend_databases` | `minutes` (optional) | with Enhanced security | `websocket.py` | Suspend all learned databases — raw radio + spatial centroid only. |
| `padspan_ha/system_critics` | – | – | `ws_diagnostics.py` | Health's list of problems, most serious first, with how often rooms are mistaken for each other. |
| `padspan_ha/tags_status` | – | – | `websocket.py` | Return HA Tags integration status and followed object tag mappings. |
| `padspan_ha/telemetry_event` | `event` (optional), `screen` (optional), `counts` (optional) | – | `ws_telemetry.py` |  |
| `padspan_ha/telemetry_preview` | – | – | `ws_telemetry.py` | The report as it stands right now — same fields, same values as a send made this second would carry — shown before anyone opts in: what is… |
| `padspan_ha/telemetry_reset_id` | – | always | `ws_telemetry.py` | Gives the usage report a new install id. |
| `padspan_ha/telemetry_send_now` | – | always | `ws_telemetry.py` | Sends the usage report now. |
| `padspan_ha/tell_cancel` | `message_id` | – | `tell.py` | Cancels a waiting message, its text deleted: its sender, or an administrator. |
| `padspan_ha/tell_room` | `room`, `message` | – | `tell.py` | Announce in a room: says the message on what can speak in that room now, whoever is there, or says at once that nothing can. |
| `padspan_ha/tell_send` | `person`, `message` | – | `tell.py` | Tell a person: says the message in the room they are in, else sends it to their phone, else holds it until they are home. |
| `padspan_ha/tell_status` | – | – | `tell.py` | Tell a person: whether it is on, where a message for each person would go now, the rooms an announcement can be said in now, and the caller… |
| `padspan_ha/tester_leave_preview` | – | always | `ws_tester.py` | What leaving would do to the tester key, changing nothing. |
| `padspan_ha/tester_preview` | – | always | `ws_tester.py` | What a tester sign-up would send, shown before it is sent. |
| `padspan_ha/tester_signup` | – | always | `ws_tester.py` | Signs up as a tester, or changes the sign-up. |
| `padspan_ha/tester_status` | – | always | `ws_tester.py` | The tester sign-up, if there is one. |
| `padspan_ha/tester_withdraw` | – | always | `ws_tester.py` | Withdraws the tester sign-up. |
| `padspan_ha/traceback_get` | `start_ts` (optional), `end_ts` (optional), `obj_key` (optional), `max_frames` (optional) | – | `websocket.py` | Return traceback position frames for playback. |
| `padspan_ha/traceback_objects` | – | – | `websocket.py` | Return all object keys seen in traceback history. |
| `padspan_ha/trial_end_used` | – | always | `trial_end.py` | What stops with this house's trial, for the trial's end card: {"used": {word: count}, "general": [word]}. |
| `padspan_ha/trial_start` | `email` | always | `ws_forensics.py` | Starts the one-time PadSpan Pro trial. |
| `padspan_ha/unsuspend_databases` | – | with Enhanced security | `websocket.py` | End database suspension early — resume full pipeline. |
| `padspan_ha/vacation_lights` | – | – | `websocket.py` | The lights an evening (anchor) light can be — the ones Vacation Mode switches, by name (vacation_mode.eligible_lights). |
| `padspan_ha/vacation_log_get` | `start_ts`, `end_ts` | – | `websocket.py` | What Vacation Mode switched between two times, and when it was on. |
| `padspan_ha/vacation_preview` | – | – | `websocket.py` | What Vacation Mode would switch over the next 24 hours — a read; it switches nothing and stores nothing (vacation_mode.async_preview). |
| `padspan_ha/vacuum_cal_pending_accept` | `robot` (optional), `point_id` | always | `ws_vacuum.py` | The user accepted one pending point: THE one road into calibration. |
| `padspan_ha/vacuum_cal_pending_list` | `robot` (optional) | always | `ws_vacuum.py` |  |
| `padspan_ha/vacuum_cal_pending_reject` | `robot` (optional), `point_id` (optional), `all` (optional) | always | `ws_vacuum.py` |  |
| `padspan_ha/vacuum_findings` | `card` (optional), `robot` (optional) | always | `ws_vacuum.py` | Receivers the robovac runs' points say are placed wrongly, and What the robovac found (_found_now). |
| `padspan_ha/vacuum_found_act` | `robot` (optional), `finding_id`, `action`, `answer` (optional) | always | `ws_vacuum.py` | One finding of What the robovac found: Ignore it, put it off (later), answer its door question, Apply its receiver's place, or Undo what an… |
| `padspan_ha/vacuum_import_commit` | `robot` (optional), `floor_id` (optional), `name` (optional), `include_rooms` (optional), `vacuum_entity` (optional), `keep_rooms` (optional), `fit` (optional) | always | `ws_vacuum.py` | Write the previewed candidate: a new map, its placement, new rooms only. |
| `padspan_ha/vacuum_import_preview` | `robot` (optional), `json_text` (optional), `url` (optional), `entity_id` (optional), `floor_id` (optional) | always | `ws_vacuum.py` | Parse a robovac's map into a candidate. |
| `padspan_ha/vacuum_link_set` | `robot` (optional), `enabled` (optional), `vacuum_entity` (optional), `walker_enabled` (optional), `walker_tag` (optional), `unlink` (optional) | always | `ws_vacuum.py` | Turn the live position / the walker on or off. |
| `padspan_ha/vacuum_robot_control` | `robot` (optional), `action`, `mode_picked` (optional) | always | `ws_vacuum.py` | Start, Pause or Dock, through Valetudo's BasicControlCapability (not while a run goes); for a robovac picked in Home Assistant, through its… |
| `padspan_ha/vacuum_robot_home_set` | `robot` (optional), `on` | always | `ws_vacuum.py` | The robovac card's switch to send it home on an error also in cleans started outside PadSpan (off until turned on). Without it, only a clean PadSpan knows is its own goes home on one: in the unclear case (after a stay on its dock, on a robovac that does not say whether its job goes on and gives no count of its clean) nothing is sent; after a Home Assistant restart, on such a robovac, only once its first Cleaning since shows the same clean: its count going on from where it was, and its own clean time longer than the time since PadSpan last read it. Before that it is not sent, and its card says it stands. A robovac that reports its job is answered as before, after a restart too (robot_mark.home_answers). |
| `padspan_ha/vacuum_robot_level_set` | `robot` (optional), `level` | always | `ws_vacuum.py` | The robovac calibration slider (vacuum_use.py): how much each room run and each Beacon program pause adds to calibration from now on. |
| `padspan_ha/vacuum_robot_set` | `robot` (optional), `url` (optional), `user` (optional), `password` (optional), `wifi_moving` (optional), `entity` (optional), `presets` (optional) | always | `ws_vacuum.py` | The robovac's Valetudo address, and its user and password when Valetudo asks for them; and the switch "Collect Wi-Fi while it cleans" (vacu… |
| `padspan_ha/vacuum_robot_start_mode_set` | `robot` (optional), `mode` | always | `ws_vacuum.py` | The robovac card's **New cleans start as**: the mode (vacuum, mop, both, or last used) every clean PadSpan starts sets the robovac to first. |
| `padspan_ha/vacuum_robot_status` | `robot` (optional), `rooms` (optional), `map` (optional) | always | `ws_vacuum.py` | The robovac card: the robovac as its Valetudo reports it, what a run needs, the last runs. |
| `padspan_ha/vacuum_robot_use_apply` | `robot` (optional), `leave` (optional), `undo` (optional) | always | `ws_vacuum.py` | Apply the slider's level to the earlier room runs, leave them as they are, or undo the last apply. |
| `padspan_ha/vacuum_run_confirm` | `robot` (optional), `run_id`, `on` | always | `ws_vacuum.py` | The stops an earlier version held for "Is the tag still on the robovac?" (none are held now: the tag counts as on): on puts them into calib… |
| `padspan_ha/vacuum_run_start` | `robot` (optional), `room` (optional), `ok_untested` (optional) | always | `ws_vacuum.py` | Start a room location run (every room, or one): calibration is backed up first. |
| `padspan_ha/vacuum_run_stop` | `robot` (optional) | always | `ws_vacuum.py` | Stop the run going: the robovac is sent home, the points so far stay. |
| `padspan_ha/vacuum_run_undo` | `robot` (optional), `run_id` | always | `ws_vacuum.py` | Remove exactly one run's points from calibration. |
| `padspan_ha/vacuum_status` | `robot` (optional) | always | `ws_vacuum.py` | The import block's read, never refused (the robovac's features' gate is not on it): the link, the walker, the pending count and the runs, s… |
| `padspan_ha/version` | – | – | `websocket.py` | Return version info. |
| `padspan_ha/walk_pose` | `walk_id`, `t`, `x` (optional), `y` (optional), `z` (optional), `yaw` (optional), `lost` (optional) | always | `lidar_walk.py` | One pose of the walk's AR session (t: the phone's clock, unix seconds; x, y, z: the session's world, metres; yaw: radians about +Y), or los… |
| `padspan_ha/walk_start` | `map_id`, `device_id` | always | `lidar_walk.py` | Start a walk on a placed room scan: the device's readings sampled live from now on. |
| `padspan_ha/walk_stop` | `walk_id` | always | `lidar_walk.py` | End a walk and save it: its readings paired with its poses, laid on the house, and saved as calibration points marked as a LiDAR walk, at e… |
| `padspan_ha/wled_backups` | `action` (optional), `backup_id` (optional), `pin` (optional) | – | `ws_wled.py` | List, take, or read a stored backup of a WLED device's cfg/presets. |
| `padspan_ha/wled_cfg` | `patch`, `base_hash`, `reboot` (optional), `pin` (optional) | always | `ws_wled.py` | One /json/cfg write, done safely (safe_cfg_write). |
| `padspan_ha/wled_devices` | – | – | `ws_wled.py` | Every WLED device HA knows, with its light entities — for teaming. |
| `padspan_ha/wled_exact_list` | – | – | `wled_exact.py` | Which WLED lights PadSpan runs — for the Atlas's routing. |
| `padspan_ha/wled_exact_set` | `exact` (optional), `hold` (optional) | always | `wled_exact.py` | Who gives this light its instructions: WLED sync or PadSpan (and the "put the look back" switch). |
| `padspan_ha/wled_get` | `path` | – | `ws_wled.py` |  |
| `padspan_ha/wled_identify` | `seg_id`, `seconds` (optional) | – | `ws_wled.py` |  |
| `padspan_ha/wled_live` | – | – | `ws_wled.py` |  |
| `padspan_ha/wled_look_get` | `compare` (optional) | – | `wled_exact.py` | The device's record. |
| `padspan_ha/wled_look_remember` | `team` (optional), `preview` (optional) | always | `wled_exact.py` | Remember the look as it is now (only when someone asks — an accidental state never becomes the look): GET /json/si, then /json/cfg. |
| `padspan_ha/wled_look_use_history` | `index` | always | `wled_exact.py` |  |
| `padspan_ha/wled_matrix` | `enabled`, `panels` (optional), `pin` (optional) | always | `ws_wled.py` |  |
| `padspan_ha/wled_power` | `entity_id`, `on`, `brightness` (optional), `transition` (optional), `source` (optional) | – | `wled_exact.py` | On (with the look) / off / a brightness, for an exact light — open to any user, as HA's own light control is. |
| `padspan_ha/wled_state` | `body` | – | `ws_wled.py` | POST /json/state — live changes; persisting keys need an admin. |
| `padspan_ha/wled_team_mode` | `team_id`, `mode` | always | `wled_exact.py` | Run this team by WLED sync or by PadSpan. |
| `padspan_ha/wled_teams_get` | – | – | `ws_wled.py` | The WLED teams (devices that act as one light). |
| `padspan_ha/wled_teams_set` | `teams`, `base_hash` (optional) | always | `ws_wled.py` | Saves the WLED teams. |
| `padspan_ha/zigbee_twin_use` | `entity_id`, `twin` | with Enhanced security | `zigbee_twins.py` | Use the Zigbee2MQTT copy's entity wherever PadSpan uses its duplicate's (async_use_twin): {ok, moved, settings}. |
<!-- /generated:websocket -->
