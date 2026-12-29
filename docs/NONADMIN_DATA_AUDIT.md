# What a non-admin user receives from PadSpan HA

An audit of every WebSocket command, subscription and HTTP view that a Home Assistant user who is
**not** an administrator can call, and what each one sends back. Written for the Enhanced security
trim (`ws_common.trim_if_enhanced_security`, December 2026). It names field keys and files only; it
holds no data from any house.

## How to read it

**Carries** marks what the answer holds:

| Mark | Meaning |
|---|---|
| R | raw RSSI or other signal strength (dBm, `rssi`, `tx_power`, a receiver's Wi-Fi signal) |
| P | per-receiver readings or distances (a list or map keyed by receiver with a reading in it) |
| L | a list of the receivers themselves (their ids, names or positions) |
| A | device addresses (MAC), IRKs or iBeacon UUIDs |
| C | calibration points |
| O | other people's raw data (every tracked device, not only the caller's) |

Two facts run through the whole table:

- **An object's key is an address.** A tracked device's key is `ble:<MAC>`, a bare MAC,
  `ibeacon:<UUID>:<major>:<minor>`, or, for a phone known by its IRK, `irk:<the IRK in hex>`
  (`private_ble_resolver.py`, `canonical_id`). So anything keyed by object key carries A, and for an
  iPhone it carries the IRK itself, whatever field it is in.
- **A receiver's `source` is usually its Bluetooth MAC.** Anything keyed by source is L, and A too.

**Before** is the gate as it was before this change: *admin* (`require_admin`), *switch*
(`@admin_if_enhanced_security`: refused to a non-admin only while Enhanced security is on) or
*open*. **Now** is what a non-admin gets while Enhanced security is on: *trimmed* (its answer goes by its
declaration in `member_answers.py`, and the stand-ins in its message are turned back by
`@trim_if_enhanced_security`), *declared* (its answer goes by its declaration; it takes no stand-ins back), or
*refused* (switch).

With Enhanced security **off**, every answer is exactly what it was before this change, but for a phone's key.

## A phone's key, Enhanced security on or off

A phone's IRK goes to no one who is not an administrator (the owner's rule, `ws_common`'s phone-key rule). Every
`padspan_ha/*` command is registered again behind `keys_guarded` (`guard_every_command`, the last step of
`websocket.async_register_websockets`), so it holds for every command, one added later too: for a non-admin, every
key this house holds (in hex either case, with separators, in every byte order the resolver tries, or base64) and
anything written as a key (after `irk:`, `irk_` or `irk=`) becomes its stand-in in every answer, refusal,
exception and pushed update, the same stand-in the trim gives it. A key's stand-in sent back is turned into the key
again before the command sees it only as a whole value in a field that names a device by its key
(`ws_common._KEY_PLACES`: the follow lists, the settings keyed by device, a command's key or address field), so a
page saving what it was shown keeps every key, and no label, name or message can carry one: there it stays the
stand-in, and a key a non-admin typed there is refused. A stand-in this house never made is refused whatever its
prefix. With the switch on, the trim's own way back turns them back, by the same rule for keys. Every command on a
connection meets the same guard, so a command that knows its caller by the connection (a screen's own entry) finds it. Entity attributes and `padspan_ha.dump_devices`
(for a non-admin caller) carry no key either, and a phone's room-change tag id is `padspan_` and its PadSpan ID
(`tag_integration.room_change_tag_id`); PadSpan removes its old `padspan_irk_<key>` tags at start, and Repairs
names any automation or script still waiting for one.
`tests/test_phone_keys_admin_only.py` calls every registered command as a non-admin, switch off and on, and
`tests_ha/test_phone_keys.py` does it in a real Home Assistant.

## The trim

While Enhanced security is on, every answer and update to someone who is not an administrator leaves through one
place, the guard every `padspan_ha/*` command is registered behind (`ws_common._KeyGuard`, the same guard as the
phone-key rule), and goes as its command's declaration in `member_answers.py` lets it (`ws_common.member_view`):

- only the fields the declaration names go, each in the place it names (a declaration is lines of paths:
  `objects.list.{key room x_m}`, `rooms.*.{floor_id}` for a map keyed by data, `plan.**` for a drawing the owner
  makes, which goes whole). Every other field is left out, whatever it is called, so a field added to an answer
  later is hidden from members until someone declares it, and a reading is never let through by a name no rule
  thought of (until December 2026 the trim searched for keys and spellings to drop, and each review found one
  more). A list or map a screen walks (`sources`, `scanner_readings`, `fingerprints`, `advertisements`, ...) may be
  declared empty: it goes as an empty one;
- a command no declaration names answers a member with Enhanced security's refusal, and an update it pushes is not
  sent. Every command a member can call is declared, or refused by its decorator (`require_admin`,
  `@admin_if_enhanced_security`): `tests/test_member_answers.py` walks every registered command, and fails on one
  that is neither, and on a setting in `DEFAULT_SETTINGS` that is neither declared for members nor withheld
  (`member_answers.SETTINGS_WITHHELD`: each receiver's signal offset and threshold, where alarms go, the backend's
  own). A declaration says why it lets a whole value through (`**`) or a whole answer (`Nothing(reason)`);
- over what may go, a second net turns addresses, keys and IDs in its text into stand-ins (below). It only ever
  hides more, and it never decides that a field may go;
- every MAC becomes `HIDDEN-` and 12 hex digits (upper case, as screens compare addresses): written
  with colons (`AA:BB:CC:DD:EE:FF`), with dashes (BlueZ's `AA-BB-CC-DD-EE-FF`), or as twelve hex digits
  with no separator when that is the whole value or follows a colon (ESPresense's `D0C050D1E9C4`, an
  unnamed ESPresense device's name, `ble:D0C050D1E9C4`). A stand-in sent back turns into the address with
  the separators it had (colons, dashes or none), in upper case: a lower-case ESPresense name comes back as
  `D0C050D1E9C4`. Every IRK after `irk:` or `irk_` and every iBeacon UUID after `ibeacon:` or
  `ibeacon_` becomes `hidden-` and 12 hex digits, in values and in map keys alike. In an entity's
  `unique_id` and a followed object's `tag_id`, addresses spelled with underscores or no separator at
  all are found too (each the same stand-in as the colon spelling), and in `ingest_rules` the bare UUIDs
  under `uuids`;
- a PadSpan ID worked out from a key (an unsaved device's, `device_registry._ephemeral_padspan_id`, and
  a saved one that started that way) could be worked back to the address, so it becomes another
  `ps_` and 12 hex digits. Only an ID the device registry made random and marked so (`random_id`, set
  when such a device is saved) goes out as it is, so Follow links that name it work; a device saved
  before the mark existed cannot show which kind its ID is, so its ID gets a stand-in too;
- parts of an address: a device's `prefix` (its first three bytes) is left out (its maker is in
  `company_name`), the summary's `common_prefixes` is emptied, a default iBeacon name's UUID digits
  ("iBeacon fda50693") and a split beacon's last three bytes ("(00:00:41)") get stand-ins, and so does
  a bare UUID in a value named `state` (a Companion App BLE Transmitter's `UUID-major-minor`) and in
  Bermuda's iBeacon key (`<uuid>_major_minor`). The iBeacon digits are hidden wherever "iBeacon " comes
  before them ("Kitchen iBeacon fda50693"), and three bytes in brackets with colons or dashes ("Tag
  (6A-12-99)") too. A name a device advertises itself ("ATC_6A1234", a sensor's last three bytes after
  an underscore) is its own and stays: it is no more than anyone nearby hears;
- twelve hex digits standing alone anywhere in text ("D0C050D1E9C4, from its company number.") get a
  stand-in: not after a dot, a dash or an underscore, and not inside a longer run, so an entity id's
  tail, a map id (16 digits) and the stand-ins' own digits are left alone. In text they must include a
  letter a-f, so a phone or order number ("+447911123456", "202612210040") is left alone; the
  tradeoff is that an all-digit address in the middle of a sentence is too. As a whole value or a
  key's part (after a colon, a bracket or a quote, up to the end, a space, punctuation or a quote:
  "No device ble:202612210040.", "(202612210040)"), twelve digits are hidden letters or not;
- the Entities audit (`ha_entities_audit`) sends no state for a distance sensor (`distance`,
  `scanner_distance`): that state is a reading. The entity and its type are sent, and no `unique_id`: a
  receiver's distance sensor spells the receiver's address in both its entity id and its unique id, and the
  unique id's address went out as its stand-in, so the row told a member which stand-in that receiver is on every
  other screen.

Each stand-in is an HMAC with this install's own secret, made once and kept in PadSpan's internal
store `.storage/padspan_ha.enhanced_security`. It is no setting: nothing in Settings shows or changes
it, and PadSpan's own backups don't carry it; a Home Assistant full backup does, as it holds all of
`.storage`, so a house restored from one keeps its stand-ins. So a stand-in is the same in every answer and after a restart (a
followed device, Follow's saved device, `?follow=` links, a room's list, Traceback and the Atlas
still match up) and means nothing outside this house. The real values behind the stand-ins in use are
remembered; the least used go first after 50,000.

What stays: rooms, floors, positions (`x_m`, `y_m`, `x_frac`, `y_frac`), confidence, labels and
names, saved devices' random `padspan_id`s, kinds, ages and counts.

A stand-in the caller sends back (Follow, "this is me", a Traceback key, a device's "how known",
Assign) is turned back into the real value before the command runs, but only where it was given:
the string turned back must hide again into exactly what was sent (case aside). A stand-in moved out
of its place (an IRK's or iBeacon UUID's without the `irk:` or `ibeacon:` before it, a MAC's with a
hex digit glued in front, a bare one with a letter after, any of them put in a setting that never
holds one) would otherwise read back as the real value, so it is refused with `not_found` and never
searched for. The same goes for a `ps_` stand-in, in any case: Follow upper-cases what it stores, and
`PS_…` is matched and hidden again like `ps_…`.

A guess is refused too. A trimmed screen is never sent a real address, so a string from a trimmed
caller with no stand-in in it, but with something the trim would hide, was typed: echoed back as a
stand-in, it would tell the member which stand-in a guess has. "Something the trim would hide" is
checked in every form the settings store or show the string in: as sent, without the spaces around
it, upper- and lower-cased (Follow upper-cases its keys, and "ﬀ" upper-cases to "FF"), and, for a
followed key (`follow_add`, `follow_remove`, `followed_addrs`, `locate_self_key`), its Tags id
(`padspan_` and the key with every other character an underscore), which spells spaced, dotted or
mixed-separator addresses as one. A followed key with a stand-in in it must be exactly an object key's
shape (`ble:HIDDEN-…`, `irk:hidden-…`, `ibeacon:hidden-…:major:minor`, a split beacon's `…:HIDDEN-…`).
The Tags-id check is for followed keys only: elsewhere (a device's "how known") a receiver named the
Shelly way still goes through. The checking works stand-ins out without remembering any, so raw values
sent in bulk cannot push the stand-ins other screens use out of memory.

Follow's Test (`notify_test`) and Assign (`radio_area_set`) refuse the same way: a key or receiver
source that is unknown, forged or a raw guess gets "reload the page" and nothing is sent or changed.
For Assign, three or more hex bytes in the receiver source beside its stand-ins, with any one
character or none between them (`C4-7C:8D-6A:12-34`, `C4 7C 8D`, `c4.7c.8d`, `c4/7c/8d`, `c4,7c,8d`),
count as a guess. A trimmed caller's receiver is matched only by its stand-in (an address) or a Home
Assistant device's whole name, never by part of a name, so a typed fragment ("c47c8", "a8032abcd")
finds nothing; an ambiguous name answers as "no device" without naming the devices. The typed-hex check
runs on the source's slug too (any run of separators as one), and a whole name typed without a
stand-in is accepted only if it holds nothing the trim would hide: "Kitchen proxy (C4:7C:…)" is shown
to a member as "Kitchen proxy (HIDDEN-…)", so typing its real name means guessing the address. One
side effect: a member who types a receiver name with three or more hex-looking pairs in it ("Facade",
"espresense-a1b2c3") is refused too. That is rare, since the panel's Assign sends the receiver's Home
Assistant device id, not its name. A trimmed caller's
area is checked before the receiver, so a bad area answers the same whether the receiver was found.

A device's "how known" (`device_how_known`) works from fields the screen sends, some of them only
echoed into its sentence; for a trimmed caller every string in them, at any depth (`service_uuids`,
`all_addresses`, `device`), keeps the stand-in it was sent as, never its real value, and the raw
payload bytes (`manufacturer_data`, `service_data`) are left out, as the trimmed screen has them empty
anyway. A member's Follow
writes no label: a label makes the device's Home Assistant entities, whose ids and attributes carry its
address, and labelling is an administrator's while the switch is on. Their Follow works without one. And `tags_status` gives a trimmed caller a tag id only for a followed
key this house knows: labelled, or in its device registry, which includes devices seen lately (the
registry's short-lived list of unsaved devices).

Followed keys from ESPresense (`ble:IRK:hidden-…`, `ble:TILE:HIDDEN-…`, `ble:IBEACON:hidden-…-100-1`) and
Bermuda (`hidden-…_100_1`) have their own shapes, accepted too; one sent back comes back with its hex in
the case its key had it.

A stand-in not remembered is looked for among everything the house knows (its settings, devices and
the live snapshot); one still not found is refused with `not_found`, "That device is no longer known
here: reload the page", and changes nothing.

Every member's screen polling the same snapshot build gets one copy made by its declaration (one slot for the slim copy, one
for the full one), and each address's stand-in is worked out once, so the trim is not repeated per
screen. A new search for a stand-in not remembered starts at most every 10 seconds, whoever asks, and
once per snapshot build: one still not found stays unknown until the next build. A request arriving
while a search runs waits for it and looks again, so two screens open across a restart both find
their devices. The search skips trimming the snapshot only when the full copy of that build was
made, since the slim copy leaves strangers out.

Stand-ins this house remembers are turned back for every caller, administrators too: a page still
showing them after the switch went off, or after its user was made an administrator, never saves one
(into `followed_addrs`, say). No real address or key has a `hidden-` stand-in's shape. A real
PadSpan ID does share a `ps_` one, but only a remembered stand-in is turned back, so administrators'
real IDs, and their answers, do not change.

A refusal sent to a trimmed caller, and the text of an exception that escapes a command (which Home Assistant
sends as the error), have their addresses and worked-out PadSpan IDs hidden the same way, by the guard, for every
command: a HomeAssistantError is replaced by a new one of its kind with hidden words and placeholders (its
text is kept once read), and each error of a schema error is hidden in place.

An administrator is never trimmed.

## WebSocket commands open to a non-admin

### Trimmed now

| Command | Module | Returns | Carries | Before | Now |
|---|---|---|---|---|---|
| `live_snapshot` | snapshot_builder | the live snapshot: objects, radios, adverts, room lists | R P L A O | open | trimmed |
| `objects_held` | snapshot_builder | strangers' object rows left out of a big crowd's update | R P L A O | open | trimmed |
| `adverts_held` | snapshot_builder | raw advertisements held back from the snapshot | R P L A O | open | trimmed |
| `status` | websocket | the coordinator: `room_tag_map` (room to object keys) | A O | open | trimmed |
| `model_get` | websocket | floors, rooms, `scanners` and `scanner_positions_m` keyed by source, `beacon_positions_m` keyed by object key | L A | open | trimmed |
| `movement_history_get` | websocket | room changes: `device` is the object key | A O | open | trimmed |
| `lost_and_found_get` | websocket | last rooms of identified devices, keyed by object key | A O | open | trimmed |
| `traceback_get` | websocket | 7 days of positions: `k` (key), `rssi`, `src` (best receiver) | R L A O | open | trimmed |
| `traceback_objects` | websocket | every object seen in the window: `key`, name, kind | A O | open | trimmed |
| `insights_get` | websocket | time in each room per object, keyed by object key | A O | open | trimmed |
| `tags_status` | websocket | followed tags: `object_key`, `tag_id` (the address with underscores) | A O | open | trimmed |
| `settings_get`, `settings_set` (reply) | ws_settings | the settings: `followed_addrs`, `room_tag_map`, `excluded_objects`, `scanner_offsets`, `scanner_min_rssi`, `excluded_scanners`, `excluded_since`, `atlas_3d_carries`, `ingest_rules` hold addresses and sources | L A | open (`irk_hex` already left out for a non-admin) | trimmed |
| `calibration_get` | ws_calibration | every calibration point with `scanner_readings` (`rssi_samples`, `mean_rssi`), `device_id`; the model's per-scanner stats | R P L A C O | open | trimmed |
| `calibration_beacon_profiles` | ws_calibration | per-beacon signal profiles: `device_id`, `per_scanner`, `avg_rssi`, `tx_power` | R P L A O | open | trimmed |
| `calibration_health_check` | ws_calibration | `scanner_summary` (`mean_rssi`), `scanner_anomalies` | R L | open | trimmed |
| `adaptive_fingerprints_get` | ws_adaptive | learned RSSI per room and receiver | R P L | open | trimmed |
| `ha_entities_audit` | ws_diagnostics | every PadSpan entity: `unique_id` holds the key (an IRK for a phone, a MAC with underscores), distance sensors' states | P A O | open | trimmed (no distance state) |
| `positioning_diag` | ws_diagnostics | the decision chain per labelled device: `scanners[].rssi`, `rssi_top3`, `spatial_debug` | R P O | open | trimmed |
| `propagation_health` | ws_diagnostics | path-loss fit per receiver: `source`, `rssi_1m` | R L | open | trimmed |
| `system_critics` | ws_diagnostics | `scanner_critics` keyed by source | L | open | trimmed |
| `fabric_health` | ws_fabric | `scanners`, `scanner_positions_m` keyed by source | L A | open | trimmed |
| `device_registry_list` | ws_devices | every device's identities: `mac`, `ibeacon`, `irk:<hex>` | A O | open | trimmed |
| `object_label_list` | ws_objects | labels keyed by object key | A O | open | trimmed |
| `device_how_known` | ws_objects | a sentence about the object the caller sends | (echo) | open | trimmed (the key sent back is restored) |
| `companion_discover` | ws_companion | every Companion App phone: `uuid`, `ibeacon_key`, `irk_canonical` (the IRK), `attributes`; a `debug` block with live iBeacons and their RSSI | R A O | open | trimmed |
| `private_ble_status` | ws_irk | every IRK device: `canonical_id` (the IRK) | A O | open | trimmed |
| `radio_audit` | ws_radios | every receiver: `source`, its HA device's `macs` and identifiers | L A | open | trimmed |
| `follow_alert_get` | ws_follow | Follow alerts keyed by object key (with the e-mail or notify target) | A O | open | trimmed: each alert's events, rooms and how many places it goes to, never a place (see below) |
| `room_tags` | ws_follow | `room_tag_map` keyed by room, object keys inside | A O | open | trimmed |
| `house3d_get` | ws_house3d | Live Aboard's house: `devices` keyed by `ble:<MAC>` or a receiver's source | L A | open | trimmed |
| `maps_list` | ws_maps | plans with `receivers[].source` and `beacons[].key` | L A | open | trimmed |
| `setup_phones` | setup_checks | phones followed: a nameless one shows its `irk:<hex>` or iBeacon key | A | open | trimmed |
| `occupancy_estimate` | ws_occupancy | people by name and room; a thing seen and not counted is named by its key when it has no name | A | open | trimmed |

### Declared, taking no stand-ins back

Counts, names, rooms, lights, entity ids or the caller's own input. Until December 2026 these went to a member as
they were; each now goes by its declaration in `member_answers.py` too, so a field added to one later is hidden
until it is declared. The light controller's own JSON (`wled_get`, `wled_state`) and PadSpan's record of a light's
look go whole (`**`): the light's settings and state, its MAC as a stand-in.

| Command(s) | Module | Note |
|---|---|---|
| `version`, `vacation_log_get`, `vacation_preview`, `vacation_lights`, `flood_reset` | websocket | light and sensor entity ids |
| `adaptive_status_get` | ws_adaptive | counts |
| `my_apple_devices` | ws_companion | the caller's own iPhones by name and model |
| `auto_diagnostics` | ws_diagnostics | checks; `detail` can hold the last error text |
| `fabric_truth_candidates` | ws_fabric | room shapes for one floor |
| `forensics_stats` | ws_forensics | counts only |
| `bright_import_status`, `house3d_import_preview`, `house3d_library_search`, `house3d_library_get`, `maps_image_urls` | various | files and links |
| `notify_services_list` | ws_notify | notify services; to a trimmed caller only whether the house waits, by its word (no target, no name) |
| `subzones_list`, `lights_follow_get`, `tell_status`, `tell_send`, `tell_room`, `tell_cancel`, `guests_here` | various | people by name and room (allowed; `guests_here` already gives nobody to a non-admin while the switch is on) |
| `energy_get`, `power_teams_get`, `power_team_sleep` | energy, power_team | power and lights |
| `emergency_status`, `emergency_test`, `emergency_force_off`, `emergency_member` | emergency_test | lights |
| `wled_exact_list`, `wled_look_get`, `wled_devices`, `wled_get`, `wled_state`, `wled_backups`, `wled_teams_get`, `wled_power`, `wled_identify`, `wled_live` | wled_exact, ws_wled | the light controller's own data (see below) |
| `robot_vacuum_atlas`, `robot_vacuum_clean`, `robot_fleet` | ws_robot_atlas, ws_robot_fleet | the robovac's state |
| `rooms_overlap`, `setup_tips` | setup_checks | the caller's input; tips are empty for a non-admin |
| `telemetry_preview`, `telemetry_event` | ws_telemetry | the usage report (shared-safe by its own check) |
| `screens_join`, `screens_update` | screens | a subscription: reload and announce commands only |
| `motion_reconnects` | motion_reconnects | a subscription: motion sensors' entity ids |
| `house_rev` | house_rev | a subscription: the house's revision only (a start id and a count of saves), never what was saved |
| `radio_area_set` | ws_radios | the Assign button: stays open to everyone, by the owner's rule; a receiver's stand-in source from a trimmed screen is turned back (`unhidden_for`), so Assign still works; a stale one, or hex bytes typed beside it, gets "reload the page", and a trimmed caller's area is checked first |

### Refused while the switch is on

The 79 commands with `@admin_if_enhanced_security` (`tests/test_enhanced_security.py`, `GATED`) change
the home's shared setup, or read what is an administrator's, and are refused to a non-admin while
the switch is on. One of them is PadSpan's log, `logs_get`, whose lines can name devices by address
and say which room they are in. Another is Walk a room's preview, `calibration_room_walk_preview`:
it answers from the stored calibration readings about whatever receivers it is sent, so it would
tell a member which addresses are receivers and what they read; a trimmed screen has no readings to
walk with, and saving a walk is an administrator's too. With the switch off they are open as before.

### Administrators only, always

176 commands carry Home Assistant's `require_admin` (backups, restores, IRK management, forensics
queries, capture, factory reset and the rest). A non-admin never reaches them.

## Home Assistant services

PadSpan's services (`services.yaml`) can be called by any signed-in user (Developer tools is an
administrator's, but `call_service` over the WebSocket is not). With the switch on, a call from a
signed-in user who is not an administrator is refused with "Only an admin can change this while
Enhanced security is on" (`ws_common.refuse_service_if_enhanced`). A call with no user (an automation
triggered by the house, Home Assistant itself) and every call with the switch off go on as before. A
script or automation a member starts runs as that member, so it is refused too while the switch is on.

| Service | What it does | With the switch on, for a member |
|---|---|---|
| `padspan_ha.dump_devices` | returns every tracked device's raw data (addresses, IRK keys, readings) | refused |
| `padspan_ha.set_room_tag_map` | replaces the home's room map (and its answer would confirm guesses) | refused |
| `padspan_ha.reload_screens` | reloads every open PadSpan screen (`screens.py`, off by default) | refused |
| `padspan_ha.announce` | shows a message on every open screen | refused |
| `padspan_ha.wled_on`, `padspan_ha.wled_off` | switch a light, as Home Assistant's own light services | as before |

## HTTP views

| View | Serves | Gate |
|---|---|---|
| `MapImageView` (`map_image_view.py`) | a floor plan's picture, by map id | any signed-in user (Bearer token or a signed link); no device data |
| static paths (`panel.py`) | the panel's own files, icons | none needed: shipped files only |

## Outside PadSpan's answers (not changed)

- **`dump_devices`' notification.** When an administrator or an automation runs
  `padspan_ha.dump_devices` (without `notify: false`), it posts a Home Assistant persistent
  notification listing the labelled devices by label and room, and the unlabelled entity-type objects
  by name (or, with none, by key). Every signed-in user sees persistent notifications, and an
  administrator's auto-label can be a device's address.

- **Home Assistant's tags (Follow + room-change tags).** With "room-change tags" on
  (`tags_room_events_enabled`, off by default), a followed device's move scans a Home Assistant tag
  whose id is `padspan_` and its key with every other character an underscore
  (`tag_integration.py`, `_emit_room_change`): a MAC, IRK or iBeacon UUID in plain sight. Home
  Assistant lists tags to every signed-in user. The tag id is what automations trigger on, so it is
  the same however the device came to be followed, and the trim does not change it: with the switch
  on, a member's Follow (by stand-in) still puts the real key there. Turn room-change tags off where
  that matters; it is outside the switch, like the entity ids below.
- **Entity attributes: under the switch since 2026-12-22 (the owner's choice).** Home Assistant shows
  every entity's attributes to every signed-in user, so with the switch on each PadSpan entity carries
  only the attributes its class lists as safe for anyone (`entity_attributes.shown_to_everyone`, a
  list of what may pass; an attribute added later is left out until it is listed, and
  tests/test_entity_attributes_secure.py fails until it is). For everyone, administrators and
  automations too: the area sensor leaves out `address`, `padspan_id`, `rssi`, `sources`,
  `ibeacon_uuid`, `ibeacon_major`, `ibeacon_minor`, `all_addresses` and `room_reason`'s `positioning`
  and `top_room_scores`; the distance sensor `rssi` and `tx_power`; the per-receiver distance sensor
  `scanner` and `rssi`; the tracker `address`, `padspan_id` and `rssi`. The states stay, a
  per-receiver distance sensor's distance among them. With the switch off every attribute is as
  before. Chapter 14 of the manual has the column, made from the same lists.
- **Entity ids.** A per-receiver distance sensor is named `Distance <receiver source>`
  (`sensor.py`, `PadSpanScannerDistanceSensor.name`), so Home Assistant makes its entity id from the
  receiver's MAC (`sensor.<device>_distance_aa_bb_cc_dd_ee_ff`). Home Assistant shows entity ids to
  every signed-in user, and the panel needs them as they are to read states, so the trim leaves them.
  Home Assistant's device registry, which every signed-in user can read too, holds the receivers'
  and PadSpan devices' `connections` (their MACs) and `serial_number` (the PadSpan ID). The entity
  ids, the names behind them and the device registry are outside the switch, and the Settings card
  says so; so are these, each visible in Home Assistant itself to every
  signed-in user, and each sent as it is in PadSpan's answers too, since the panel reads Home
  Assistant by them:
  - `linked_entities`: a device's Home Assistant entity ids; Bermuda's spell the device's MAC;
  - `device.device_id`: the Home Assistant device a PadSpan object belongs to (its registry entry has
    the connections above);
  - a Companion App phone's `entity_id`, whose state is its BLE Transmitter id (`UUID-major-minor`);
  - the entity registry's `unique_id`s and the devices' identifiers for an iBeacon (its UUID) and a
    device known by its address (its MAC), which the device broadcasts openly.

  A phone's IRK is no longer in a `unique_id` or a device identifier: in every house, whatever the
  switch, a phone added by its key goes by its PadSpan ID there (entity_identity.MOVED_KINDS, IRKs only;
  move_to_padspan_ids renamed the ones an older version made from the key,
  `padspan_ha__irk_<hex>__tracker` among them; a start whose device list cannot be loaded keeps those for
  that start). Home Assistant keeps each renamed entity's old unique_id in its entity registry file as
  `previous_unique_id`, an IRK phone's with the IRK in it: no user is sent it, but it is in Home
  Assistant's backups. With Room-change tag events on, each tag's id is made
  from the device's key (tag_integration._sanitize_tag_id), and Home Assistant's Tags list shows it to
  every signed-in user, a phone's IRK too.
- **Receiver names.** A receiver named the Shelly way, `shellyplus1pm-a8032abcdef0`, carries its own
  MAC in the name with neither separators nor a colon before it, so the trim leaves that name as it
  is (a receiver's MAC, not a person's device); the same MAC written with colons beside it is hidden.
- **Bus events.** `padspan_device_arrived`, `padspan_room_change`, `padspan_nfc_identify_result`
  (with `rssi`) and `padspan_phone_autolinked` carry object keys. Home Assistant lets a non-admin
  subscribe only to its own short list of event types, which these are not on.
- **Follow alerts' places.** With the switch on, someone who is not an administrator reads each Follow
  alert as its events, its rooms and how many places it goes to (`_places_n`), with "An administrator
  sets where it goes": no e-mail address, no notify target and no target's name, and no Test of its
  places (`notify_test` is refused to them, as the save is). The owner's choice of 2026-12-28. With the
  switch off, every user gets the alerts as before.
- **WLED's own data.** `wled_get` passes WLED's JSON through (its own MAC, IP, Wi-Fi signal and Wi-Fi
  scan). That is the light controller's data, not anyone's whereabouts.
