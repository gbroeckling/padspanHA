# What changes when you update from 0.38.360

### Read this before you update
- **Phones followed by their key get new IDs, once.** The first start after the update renames their entities' and devices' IDs in Home Assistant to their PadSpan ID. Entity IDs, names and history stay, so automations and dashboards keep working. Home Assistant may log a warning about it at that start; it is harmless. Going back to an older version afterwards makes a second set of entities for those phones, with `_2` after their entity IDs.
- **Near a busy street (more than 2,000 unnamed Bluetooth devices in the history), reload the panel after updating.** A panel left open from before shows no older passers-by until it is reloaded.

### What changes when you update
In Home Assistant:
- **Enhanced security: nothing is hidden until you answer.** If it is on in your home with no choice of it on record (it turned itself on in every home first set up on PadSpan 0.38.270 to 0.38.367, every stable until now, unless someone turned it off), an administrator is asked once on the Overview: **Keep it on** or **Turn it off**. Nothing in PadSpan's entities changes before that answer. **Keep it on** takes `rssi`, `tx_power`, `sources`, `scanner`, `address`, `all_addresses`, `padspan_id`, the `ibeacon_` attributes and Why This Room's `positioning` and `top_room_scores` out of PadSpan's entities and makes every distance sensor for one receiver unavailable, so automations and dashboards that read them get nothing; the room, and the distance to the receiver that hears a device best, stay. **Turn it off** keeps everything as it was. A home that already answered on a beta, or turned it on itself, stays as it is; a beta home that had the card and had not answered gets these back at the first start, until an administrator answers.
- Every Area sensor has a new `floor_unsure` attribute, kept out of the recorder.
- An alarm whose target can't take it shows in Home Assistant's own notifications. A Follow, guest, Yesterday at home or Tell notice to an unavailable target counts as not sent.
- Alerts set to Auto-detect are saved once with the target they resolve to at the update, and shown by name. Nobody new is told.
- A phone's key goes only to administrators. With Room-change tag events on, a phone's tag now goes by its PadSpan ID; the old tags are removed, and a Repairs notice names any automation still using one.
- With Enhanced security on, someone who is not an administrator sees rooms but no radio data, and `dump_devices`, `set_room_tag_map`, `reload_screens` and `announce` refuse them and the scripts they start. Automations call them as before.
- A power team lets someone else's "off" stand instead of switching the bulb back on.

Positions and learning:
- Any door or window with a sensor stops counting as a wall while it is open (only metal ones did); a cover or garage opener counts too.
- A reading taken right beside a receiver no longer steers positions, and nothing is learned while a move is held back.
- A device you set anything on (an alert, a height, a guest tag, a rule) is never merged with another on a guess.
- A phone found by its saved key shows in Live Aboard, the Atlas, the pickers and Traceback.
- Calibration's test counts spots a method can't place as misses, so its big score may name the other method.

On screen:
- The Atlas rail has a word under every icon. Touch screens and walls get finger-sized controls and words beside icons, and on a wall every card opens at one size.
- Atlas cards close with ✕, a tap outside or Escape; a "Showing: … only" chip tells you a filter is set; Ctrl or ⌘ with the wheel zooms the flat Atlas.
- The Overview has a ⟳ 90° button; an Overview wall no longer has "▣ Flat map".
- The maps draw each beacon and device at its own spot, and Live Aboard keeps names apart.
- Calibration, Settings → Scanner Map, the Radio verifier and the Flat map draw your traced rooms instead of the plan picture.
- A temperature that holds steady keeps its number instead of "–°". How long a temperature, humidity or air reading stays shown is yours to choose: Settings → Atlas → Atlas — Mapped Light Control, 1, 2, 4 or 6 hours (1 unless you pick longer). Where a device reports a "last seen" time, a dead sensor no longer shows its old number after a restart.
- Live Aboard keeps the view you turned to and asks before you leave an unsaved Edit or Furnish.
- Deleting or replacing a preset and the Reset buttons take a second tap; a full list of 20 presets refuses a new one instead of dropping the oldest.
- Traceback names the receiver that hears a device best.

Backups, licence and report:
- Deleting a map with calibration points, a robovac's Undo, the Radio verifier's Remove and five receiver tools take a calibration backup first.
- At most 2 free offers in a row per email or home.
- The opt-in usage report, only if on, counts more of the newer features, and Settings lists all it sends.

### New, and off until you turn it on
- Settings → Tracking → Positioning and calibration → Positioning Choices: A room drawn inside another wins; Decks and patios count as outdoors; Learn what each kind of wall costs; Held readings count in all of positioning; Count a floor only where there is one; Use room raises and how each device is kept (with each device's height in its own window); The stairs are the way between floors; Use the rooms' connections; Closed doors are walls; Parked things outside show as Outside (and your parked things under it).
- Settings → Atlas → Atlas layout → Regrouped (try it): the Atlas regrouped, in English, German, French and Dutch.
- Settings → Atlas → Wall screens → Calmer 3D at night.
- Settings → Atlas → In the room's card → Ripple's radio links.
- Settings → Tracking → Performance → Low-power refresh.
- The robovac card: Also read small rooms as it cleans.
- For the PadSpan iPhone app (coming soon): Walk for true positions, the Atlas full screen, and a spare iPhone as the key reader.

Below: what this version adds, then every version since 0.38.360, newest first.
