# Home Assistant keeps running while PadSpan works out its devices; Low-power refresh

### New
- **Low-power refresh** (Settings → Tracking → Performance, off by default). For a small machine, such as a Raspberry Pi or a Home Assistant Green: PadSpan works out its devices and rooms at most once every 10, 15, 30 or 60 seconds, and every screen and the room updates share that one update, so a room can change up to about twice that much later (at 60 seconds, about two minutes). Off, everything is as before. A calibration capture (Pin & Listen, Beacon Tune, the guides, Walk a room, the Radio verifier) still records what the phone hears where it is now: while one collects, its screen gets updates as fresh as with the setting off, and a reading counts only for 10 seconds from when it was heard, however old the update that carried it. The opt-in usage report says only whether it is on. Thanks @Oltonaut (#118).

### Changed
- **A change that takes effect at once shows at once.** A rename, a label or a setting saved while PadSpan was working out its devices could show the list from just before for up to two seconds; that list is no longer kept for the next screen.
- **The opt-in usage report** says how long each build held Home Assistant's event loop, so slow machines that still wait can be found. Numbers only.

### Fixed
- **PadSpan no longer holds up Home Assistant while it works out its devices.** Every few seconds PadSpan builds its list of every device it hears, and with a big Bluetooth crowd that took seconds on a small machine, all of it on Home Assistant's event loop: nothing else in Home Assistant ran meanwhile, and a Zigbee radio waiting that long for an answer was restarted. The work now runs beside Home Assistant, which only waits for the few short steps that read its own state and PadSpan's stores. With 9,000 strangers in the history and 5,000 addresses on the air, Home Assistant waited about 420 ms a build, the longest single wait 220 ms, on a desktop computer (a small machine takes several times as long); now about 65 ms, the longest 45 ms. What every screen shows is the same as before. Thanks @Oltonaut (#118).
