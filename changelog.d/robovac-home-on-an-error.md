# The robovac comes home on an error, and its beacon counts as on

### New
- **A robovac that stops with an error goes home.** When it stops in a clean PadSpan started and the error lasts half a minute, PadSpan sends it to its dock, and once more if it only stands paused after that. Its card and the Atlas say where it stopped and whether it got home or needs a hand. For cleans started in the robovac's own app there is a switch on its card, off until you turn it on.

### Changed
- **The beacon on the robovac counts as on.** Every reading of a clean is used, and PadSpan no longer asks "is the tag still on the robovac?". Only a clean in which the tag was found to have come off leaves readings out, and then only those from after the last good one. **Look for points in earlier cleans** on the robovac's card goes through older cleans again: many left out good readings. Nothing is added until you press, and each clean has its own Undo.

### Fixed
- **A clean cut short keeps its calibration points.** They were only worked out once the robovac was back on its dock, so a robovac stuck somewhere gave none. Now they go in once an error has lasted half a minute, and its stops go on when it cleans again.
- **A stop for a reading is no longer thrown away while the robovac is still coming to rest.** PadSpan took the last half metre for someone moving it.
