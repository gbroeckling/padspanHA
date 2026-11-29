# Field check: a Dreame / MOVA robot on stock firmware

The steps of the robot plan's §9.9 (work package WP8) for the owner's MOVA P10
Pro Ultra, run while it is still on stock firmware and reached through Home
Assistant's Dreame integration (Tasshack `dreame_vacuum`). They settle what
the fakes and the Dreame driver can only guess from source: the shapes Home
Assistant really gives, how fresh the robot's place is, and whether the P10
cruises to a point or emulates the go-to with a tiny zone clean.

**The rule for every step:** a step that writes to the owner's Home Assistant,
changes his PadSpan, or moves the robot is marked **Needs the owner's OK**. Ask
him first, one step at a time, and do nothing of that step until he says yes.
Step 1 only reads and needs no OK. Builders test everything else on the fakes
and on a throwaway Home Assistant, never on his.

| Step | What it does | Needs the owner's OK |
|---|---|---|
| 1. Read the shapes | `tools/robot_shape_check.py`, reads only | no |
| 2. Import the live map | writes PadSpan's store (and updates PadSpan to the beta carrying WP1) | **yes** |
| 3. Drive it once | moves the robot (Beta A) | **yes**, with him at home |
| 4. The Map data camera (optional) | enables an entity in his Home Assistant, then moves the robot | **yes** |
| 5. Mark the kind tested | code only (WP9) | no field step |

## Before any step

- The P10 is paired in the MOVA app and has mapped the house once. Until then
  its map camera holds only a default calibration (the plan's `map_not_ready`).
- Home Assistant reaches it through `dreame_vacuum` signed in to the MOVAhome
  account. The integration's local mode has no map, so no position and no rooms.
- It stays on stock firmware until steps 1 to 3 are done (the plan's open
  question 3). Once it is rooted it moves to the Valetudo path, and the Dreame
  driver can no longer be checked on a real robot.

## Step 1: read the shapes (read-only)

```
pip install websockets==16.0
PADSPAN_HA_URL=http://<ha>:8123 PADSPAN_HA_TOKEN_FILE=<file> python tools/robot_shape_check.py
```

- `PADSPAN_HA_TOKEN_FILE` is a file holding a long-lived access token for that
  Home Assistant, the same convention as `tools/ha_live_check.py`. The token
  never goes into the repo, and the tool never prints it.
- It sends only four websocket reads: `get_states` (three times, 15 s apart),
  `get_services`, `config/entity_registry/list` and `config/device_registry/list`.
  It calls no service, so it writes nothing and never moves the robot. It takes
  about 30 s.
- It prints no names, rooms, positions, ids or tokens: unique ids only as the
  suffix after the robot's own prefix, values only where they are closed words.
  Keep the output with the private work notes anyway, not in the repo.

What it prints, per robot on `dreame_vacuum`:

1. The device's maker, model and firmware, and every entity on it: domain,
   unique-id suffix (`map_map`, `map_map_data`, `map_1`, `battery_level`, …),
   enabled or disabled.
2. For the vacuum, the live map camera (`map_map`) and the battery sensor:
   every attribute key with the shape of its value. Over the websocket the
   values arrive as JSON, so these are dicts and lists, not the in-process
   `Point` objects WP1 deals with.
3. The three reads: whether `frame_id`, `updated_at`, `map_id`, `saved_map_id`
   and `vacuum_position` changed, and the status words the vacuum showed.
4. The `dreame_vacuum` services and their fields, and the `vacuum` services the
   card uses.
5. What the plan relies on, one line each, `ok` or `DIFFERS`, with notes.
   It exits 1 when anything differs.

How to read it:

| Line | What it settles | If it is not what the plan says |
|---|---|---|
| `not located yet` | the robot is not paired, not mapped, or not located (`map_not_ready`) | stop; run step 1 again once it has mapped |
| any `DIFFERS` | a shape the driver codes against is not what Home Assistant gives | fix FakeDreame (`tests/robot_fakes.py`) first, then the driver, before step 2 |
| `vacuum_position {x, y, a}`, `charger_position {x, y}` | the live place and the dock (§3.6 `pose()`, the import's dock) | as above |
| `calibration_points` and the mm-per-pixel note | the map's frame; the stock P10 gave 12.5 mm per pixel, robot y up | if it differs, FakeDreame's calibration fixture is wrong |
| `rooms keyed by segment id` | the boxes `robot_rooms` and `rooms_check` use (§3.7) | `no rooms` means the map is not saved yet |
| `frame_id` / `updated_at` changed | the sample id the arrival rule needs (§3.4) | neither changing while the place changes is a `DIFFERS`: arrival would never count |
| `map_id` / `saved_map_id` the same in every read | whether the map id is stable | read again on another day and after a clean; only a stable id earns WP9's refusal |
| `vacuum status words` | the raw words beside Home Assistant's state | any word missing from the §3.6 table goes into the table and into FakeDreame |
| `vacuum_goto has a required field x / y` | the go-to call (§3.6 `goto()`) | the driver's service data must follow |
| `supported_features has the bit for …` | which card buttons are drawn | a missing bit hides that button |
| `Map data camera … disabled` | as the integration ships it | expected; step 4 is the only place it is turned on |

On the MOVAhome cloud the map refreshes every 30 s while the robot is idle and
every 10 s while it is active, so three reads 15 s apart on a docked robot show
one change or none. A read while the robot is moving shows the active rate, but
that needs the robot moving: run it again during a clean the owner starts
himself, and only when he has said yes to that.

## Step 2: import the live map and watch the marker

**Needs the owner's OK.** It updates his PadSpan and writes PadSpan's store;
nothing in his Home Assistant changes beyond the update itself.

1. Put the beta carrying WP1 on his house, the usual way: a PadSpan backup and
   a Home Assistant backup first. The update is itself part of what he says yes to.
2. Choose the floor (the plan's open question 1). A robot map links its live
   place and its runs only when it is imported onto a floor with no maps or
   rooms yet. If every floor already has a plan, the test needs a new empty
   floor in Home Assistant, which is a change to his Home Assistant: **a
   separate OK**.
3. In PadSpan: Mapping → Layout → "Import from a robot vacuum" (it shows once
   Settings → Features → Robot Vacuum Import is on, behind the Robot vacuum
   add-on). Pick the live map camera (`camera.<name>_map`, the one without a
   number), import it onto that floor, and turn its live place on.
4. Watch the robot's marker on the map: it sits on the dock, and moves when the
   robot moves (only during a clean he starts himself).

Then read, from his next report (see "Reading the counters"):

- `robot_drv:attrs_objects`: the camera's attributes held objects in-process,
  so the bug WP1 fixes is real in his house.
- `robot_drv:attrs_pose_ok`: the fix gave a live spot.

Undo: delete the imported map in PadSpan, or restore the PadSpan backup.

## Step 3: drive it once

**Needs the owner's OK, with him at home.** These steps move the robot. They
need Beta A.

Before: the robot is on its dock, nothing is scheduled in the MOVA app for the
next half hour, and he has read the one-time confirm, which says that some
robots of this kind reach a spot by cleaning a 10 cm square there at the
quietest suction (or mopping it at low water).

1. **Pick the robot** on the robot vacuum card: "How PadSpan reaches the robot"
   → through Home Assistant → the vacuum → "Use this one" (the card's words in
   plan §7, coming with WP6). This writes PadSpan's store only. Counter: `picked`.
2. **Status and battery** show on the card. Reading only.
3. **Start, Pause and Dock**, one press each, with him watching. Each one moves
   the robot. Counters: `control_start`, `control_pause`, `control_home`, and
   `control_failed` if Home Assistant refused one.
4. **One run of one small room**, with "Find mistakes and Wi-Fi only"
   (`use = "none"`: nothing goes into calibration, the stops stay in the run's
   record), so his calibration is untouched. He answers the one-time
   OK for an untested kind (`untested_ok`). The run sends the robot to one spot
   at a time and ends the moment anything looks wrong; the robot docks at the
   end.

Then read the counters below. What they answer:

| Counter | What it means for the P10 |
|---|---|
| `goto_there` ≥ 1 | the integration said "already on the selected coordinate", which only its emulated go-to says: the P10 emulates |
| `arrived_moving` | it was still `cruising_point` when it stood at the spot: it cruises, and ends a cruise in `cruising_point` |
| `arrived_idle` | it stood at the spot as `standby` or `idle`: emulated, or a cruise that ends idle (read with `goto_there`) |
| `arrived_other` | a status at arrival the plan did not expect: look at step 1's status words |
| `goto_slow` | the go-to call blocked past 30 s |
| `fresh_1_2` / `fresh_3_9` / `fresh_10_plus` | how many distinct position samples one go-to saw: the real refresh rate |
| `stop_same_frame` | a stop was kept on the arrival sample (the 30 s idle refresh) |
| `stop_moved` | a stop was dropped because the robot moved |
| `goto_unreachable` / `goto_refused` | a spot off its map / a refusal the driver could not place |

## Step 4 (optional): runs on its own walls

**Needs the owner's OK.** It changes his Home Assistant: it enables an entity.

1. In Home Assistant, on the robot's device page, enable its "Map data" camera
   (`camera.<name>_map_data`, disabled as the integration ships it). PadSpan
   never enables an entity itself.
2. Import its map from that camera, then run one room on its walls. The run
   moves the robot: the same OK as step 3, with him at home.

Read `plan_robot_map` (the run planned on the robot's walls) and the `map_*`
words. Undo: disable the camera again.

## Step 5: after the field run (WP9, no field step)

- `DreameDriver.tested = True`, so later houses get no untested OK.
- The `saved_map_id` refusal, only if step 1 (and its reruns) showed the id stable.
- Both ride the next beta. After that the stock-firmware window can close.

## Reading the counters

The counters are usage counts in the opt-in report, under `usage`, named
`robot_drv:<word>` and `robot_run:<word>`. They hold counts only, never an
entity, name, room, position, heading or address. Words marked daily count at
most once a day.

- His next opt-in report carries them.
- Before it goes, PadSpan's report preview shows the same counts without
  sending or resetting anything: "Preview what would be sent" under the usage
  report in PadSpan's Settings, or the read-only websocket command
  `padspan_ha/telemetry_preview` with the same token.

A word that is missing has not happened yet, or its package has not shipped:
the words come with WP1, WP3, WP4 and WP5 (plan §8).

| Word | Step | When it counts |
|---|---|---|
| `robot_drv:attrs_objects` | 2 | daily: a map camera's attributes held objects (the bug is real) |
| `robot_drv:attrs_pose_ok` | 2 | daily: a camera-attribute link gave a live spot (the fix works) |
| `robot_drv:kind_dreame` | 3 | daily, while the card reads a Dreame robot |
| `robot_drv:picked` | 3 | the robot was picked on the card |
| `robot_drv:control_start` / `control_pause` / `control_home` / `control_failed` | 3 | the card's buttons through Home Assistant |
| `robot_drv:state_unavailable` | 3 | daily: Home Assistant said the robot was unavailable |
| `robot_drv:status_unknown` | 3 | daily: a raw status outside the plan's table (the word itself is never sent) |
| `robot_drv:dreame_not_located` | 2, 3 | daily: the camera held only its default calibration |
| `robot_drv:untested_ok` | 3 | the owner OK'd the untested kind |
| `robot_drv:start_busy` | 3 | a start refused because the robot was busy |
| `robot_drv:map_dock` / `map_rooms` / `map_unknown` / `map_changed` | 3, 4 | what the start's map check used, and whether the map had changed |
| `robot_drv:dreame_map_other` | 3 | daily: the robot's map id differs from the import (advisory) |
| `robot_drv:plan_robot_map` / `plan_padspan_rooms` | 3, 4 | what the run planned on |
| `robot_drv:goto_sent` / `goto_there` / `goto_unreachable` / `goto_refused` / `goto_slow` | 3 | each go-to's result |
| `robot_drv:arrived_idle` / `arrived_moving` / `arrived_other` | 3 | the status at arrival: cruise or emulated |
| `robot_drv:fresh_1_2` / `fresh_3_9` / `fresh_10_plus` | 3 | distinct position samples per go-to |
| `robot_drv:stop_same_frame` / `stop_moved` | 3 | whether each stop was kept |
| `robot_run:started`, then `finished` (or how it ended), `use_none`, `points_*` | 3, 4 | the run itself, as for every robot |
