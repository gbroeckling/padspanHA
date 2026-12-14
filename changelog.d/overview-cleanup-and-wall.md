# The Overview tidied, and the Overview as a wall screen

### New
- **The Overview as a wall screen.** Open `/padspan-ha?kiosk=1` and the Overview becomes a wall, as the Atlas does with `/padspan-lights?kiosk=1`: the map fills the screen with its floors arranged for that screen, People in building and the counts in a column beside it, everything scaled for the distance. The buttons over the map fade after 30 seconds, nothing that sets things up is shown, Home Assistant's sidebar is hidden, and night dimming and the burn-in shift from Settings → Atlas → Wall screens apply too. It is a wall at the same tier as the Atlas's plain wall mode.
- **Fit to screen.** A button beside Reset on the Overview's map sets Gap and L/R so the whole house is drawn as large as your screen allows; Save keeps it. Gap now goes to 420 and L/R to ±520, the Atlas's range.

### Changed
- **A tidier Overview.** The counts under the map have small labels instead of labels as big as their numbers, and fill the row. Positioning Diagnostics sits beside People in building, over Track Your Phone, and the version line is small on the title row, so the map starts higher. The map's toolbar uses one text size, and the chips and small buttons across PadSpan are a whole 11 px.
