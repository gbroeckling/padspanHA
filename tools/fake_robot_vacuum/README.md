# A fake `dreame_vacuum` for the throwaway Home Assistant

**Test only.** A Home Assistant custom integration that shows Home Assistant what
Tasshack's [dreame_vacuum](https://github.com/Tasshack/dreame-vacuum) v2.0.3
shows for one robot, and drives a simulated robot behind it. It lets PadSpan's
Home Assistant robot drivers be run end to end on a throwaway Home Assistant,
with no robot and nothing of a real house.

- It takes the **same domain** as the real integration (`dreame_vacuum`), so
  that the entity registry's `platform` matches. Never put it on a Home
  Assistant that has the real one, or a real robot, or on the owner's house.
- It lives outside `custom_components/padspan_ha`, so it is never in the HACS
  zip (`scripts/release.py` zips that folder only) and never importable from
  the integration. HACS and hassfest read only the repository's own
  `custom_components/` folder. `tests/test_fake_robot_vacuum.py` holds all of
  this.

## What it shows

One config entry is one robot. With the name `Fake P10`:

| Entity | Unique id | What PadSpan reads |
|---|---|---|
| `vacuum.fake_p10` | `<mac>_dreame_vacuum` | the HA activity, and the attribute `status` (Dreame's own word: `cruising_point`, `standby`, `cleaning`, `returning`, `charging`, `idle`, `paused`); `battery`, `has_saved_map`, `map_count`, `rooms` (under `selected_map`), `current_segment` |
| `sensor.fake_p10_battery_level` | `<mac>_battery_level` | the battery (device class battery) |
| `camera.fake_p10_map` | `<mac>_map_map` | the live map: `vacuum_position` and `charger_position` as **Point objects** (in-process; HA's JSON turns them into dicts), `rooms` (int keys, mm boxes), `calibration_points`, `frame_id`, `updated_at`, `map_id`, `saved_map_id` |
| `camera.fake_p10_map_data` | `<mac>_map_map_data` | **disabled by default**, as in Tasshack. Its picture carries a ValetudoMap in a zTXt chunk (rooms, walls, robot and dock) |
| `camera.fake_p10_map_1` | `<mac>_map_1` | the saved map: rooms, no robot |

The device: manufacturer `Dreametech™`, model `mova.vacuum.r2491`.

The floor is three rooms (Living Room, Kitchen, and a corridor with the custom
name Hall), drawn at a stock P10's calibration (12.5 mm a pixel, Y up). Units
are Dreame's: millimetres, Y up, the heading `a` in degrees.

## How it behaves

- **`dreame_vacuum.vacuum_goto {entity_id, x, y}`** (ints, mm). It refuses with
  a `HomeAssistantError` carrying `translation_domain: dreame_vacuum` and a
  `translation_key`, raised from the robot's own error, in Tasshack's order:
  `unavailable_while_draining`, `coordinate_outside_map` (not on a room of the
  map; placeholders x and y), `low_battery` (15 % or less), and, in emulated
  mode only, `already_at_coordinate` (within 100 mm of where the last map frame
  shows the robot). Otherwise the call returns at once and the robot drives
  there at 0.3 m/s.
- **Emulated go-to** (the default, robots without a camera): status
  `cruising_point`, activity `cleaning`. When a map frame shows the robot
  within 100 mm of the target, the integration stops it: status `standby`,
  activity `idle`. It can stop a few centimetres short, as the real one does.
- **Native cruise** (`go_to_mode: cruise`): status `cruising_point`; on arrival
  it stays `cruising_point` or turns `idle` (`cruise_end`), since which one a
  real robot does is not known.
- **The map refreshes** every 10 s while active (`standby` counts) and every
  30 s idle (MOVAhome / Dreamehome cloud), or every 3 s (`cloud: other`). The
  position and `frame_id` change only then.
- **`updated_at` also moves between frames**, as Tasshack's map editor makes
  it: each go-to, a new `start`, `stop`, `return_to_base` and the end of a
  go-to stamp the live map on the next tick (0.2 s later in the real one). The
  stamp brings a new `updated_at` and camera state, with the same `frame_id`
  and the position of the last frame. Only a new `frame_id` means a new
  position.
- **`vacuum.start`** cleans the rooms in turn and goes home; **`vacuum.pause`**
  pauses and `start` resumes the same job, its `cleaning_time` and
  `cleaned_area` kept (as the real P10 does); **`vacuum.return_to_base`** drives to the dock:
  status `returning`, then `charging` (activity `docked`), then `idle` on the
  dock once full.
- **Its rooms** (vacuum.py:631-666; dreame/device.py:7093-7140, 7725-7760).
  `dreame_vacuum.vacuum_rename_segment {segment_id, segment_name}` gives a
  room its custom name at once (type 0); on a room the map does not have, or
  an unsaved map, it is dropped unsent and nothing is raised (map.py:3839).
  `vacuum_split_segments {segment, line: [x1, y1, x2, y2]}` (mm) and
  `vacuum_merge_segments {segments: [a, b]}` (the first two only) raise
  nothing and show with the next map frame, as the robot's new map does: a
  split makes the room's cells on the line's left a new room with the next
  id, "Room <id>" (a line that misses the room, or leaves it whole, changes
  nothing); a merge makes the second room the first's, if they touch.
  `max_rooms_reached` at 29 rooms. How a real robot splits a room along a
  line, and which id it keeps, are the fake's own (illustrative). Like
  Tasshack, its services.yaml describes the rename only.
- **`dreame_vacuum.fake_set`** (test only, every fake robot at once):
  `battery_level`, `located` (off: the live camera shows only the default
  calibration points and reads `unavailable`), `connected` (off: the vacuum and
  the battery sensor are unavailable), `draining`, `go_to_mode`, `cloud`,
  `cruise_end`, `goto_block_s` (each go-to call blocks that long), `saved_map`
  (off: its map in its memory only, `has_saved_map` false, `map_count` 0, no
  rooms, as the owner's P10 on 2026-11-27), and for the
  Beacon improvement program's checks `cleaning_mode` (`sweeping`, `mopping`,
  `sweeping_and_mopping`), `scheduled_clean`, and `resume_new_job` (on: `start`
  on a paused clean starts a new one, time and area back to 0, the first-run
  check's failure).

The robot keeps nothing: a restart or a reload of the entry (enabling the JSON
camera reloads it) puts it back on its dock, full, emulated, MOVAhome, its
three rooms as they were.

Each shape cites the Tasshack file and line it is copied from. What is the
fake's own (the floor, the ids, the speed, the battery drain) is marked
illustrative there.

## Not like the real one

- Tasshack's device keeps the robot's state from the vendor cloud; here it is
  in memory only.
- The map pictures are flat colour (no robot icon, no path, no obstacles), and
  the saved map is drawn in the live map's frame. On a real robot a saved map
  is in a frame of its own.
- No other Tasshack entity or service (no rooms as selects, no consumables, no
  `vacuum_clean_zone` or `vacuum_clean_segment`), and no CLEAN_AREA feature.
- Tasshack also stamps the live map on its other task-status changes
  (`dreame/device.py:1242-1262`), and asks the cloud for a new map 2 s after a
  go-to ends (`:1264-1272`). The fake does neither.

Checked on Home Assistant 2026.11.3 (2026-11-27): the config flow, the
registry rows above (the JSON camera disabled by the integration), the
attributes over the websocket (Point objects come out as `{x, y, a}`), the
pictures through `/api/camera_proxy` (840 x 880 PNG; the JSON camera's
ValetudoMap), each refusal's `translation_key` in the websocket error, an
emulated go-to (`cruising_point`, then `standby` on the next map frame), a
cruise, start, pause, resume and home.

## Putting it on the throwaway Home Assistant

On the test server, in a throwaway container (never the live one):

1. Copy `custom_components/dreame_vacuum` from here into the container's
   `/config/custom_components/`, beside a PadSpan build, and restart it.
2. Settings, Devices & services, Add integration, "Dreame Vacuum (PadSpan test
   fake)": a name and a MAC (any).
3. To read the JSON map, enable `camera.<name>_map_data` and wait for the
   reload.

## The test

`python -m pytest tests/test_fake_robot_vacuum.py` runs the simulation and the
entities on the suite's Home Assistant stubs, and checks that PadSpan's own
importer reads what the fake shows.
