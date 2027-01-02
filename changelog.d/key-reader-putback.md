# Key reader: a BLE Profile you chose stays, and the board is put back before Home Assistant stops

### Fixed
- **A BLE Profile you choose yourself stays.** Sometimes PadSpan can't put the key reader back after Add a phone, for example when it was unplugged. If you then chose a BLE Profile yourself in Home Assistant, PadSpan's next try set its old profile back over yours. Now any profile other than Heart Sensor counts as the board's own. PadSpan only puts a profile back while the board still shows Heart Sensor.
- **The key reader is put back before Home Assistant stops.** If Home Assistant stopped during Add a phone, PadSpan put the key reader's profile back. It then waited 40 seconds for a restart it couldn't see, because ESPHome stops reporting a board going away once Home Assistant is stopping. The board's advertising stayed on. PadSpan now does this at the very start of the stop, while ESPHome still reports the board, so the board gets its profile and then its advertising back. The stop waits 15 seconds at most, and a key reader that takes longer to restart keeps its advertising on. Counted in the opt-in report.

### Changed
- **The key reader's card says when its settings weren't put back.** In Add a phone, a key reader that PadSpan couldn't put back after its last use now says so: "PadSpan couldn't put the key reader's settings back after its last use. Use it and press Start: they go back when you're done."
