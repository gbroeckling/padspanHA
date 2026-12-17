# Room location runs count the beacon as on, and a warning before the robovac's camera patrol speaks

### New
- **A warning before a room location run on a robovac that may talk.** Some robovacs (Dreame and MOVA ones with a camera, through Home Assistant's Dreame integration) drive to each spot of a run in their camera patrol, and that patrol says its own message out loud even with the robovac's volume at 0. The robovac's card now says so before you start a run, and while the robovac's **Streaming voice prompt** setting is on, **Turn it off** turns it off in one press. PadSpan never changes it on its own. Other robovacs see nothing new.

### Changed
- **Room location runs count the beacon as on, as cleans have since 0.38.355.** Every spot a run stands on goes into calibration by the level on the robovac's card, and the card no longer asks "Is the tag still on the robovac?". Only a run that shows the tag came off leaves spots out, and then only those after the last one known to be good. Spots an earlier version held for that question are listed on the card with **Add them**, which backs calibration up first; nothing is added until you press.
- **A clean's row no longer says readings were "not proven taken with the tag on".** Readings an earlier version held back that way are said to be just that, and **Add them** on that clean's row adds what they give, in one press. A clean you told an earlier version had lost its tag keeps your answer, and its row says so.

### Fixed
- **"It's back on" works in a clean that started while the tag really was off.** The clean's readings from that moment on count again, and its beacon readings go on.
- **A clean started in the robovac's own app is no longer taken for PadSpan's.** On a robovac that doesn't say whether its clean is still going, one started from the app while it was recharging after PadSpan's clean, still at 60 % or less, was sent home on an error even with the switch for such cleans off. PadSpan's own clean is still sent home however it leaves its dock: from the start, after a mop wash, or going on after a recharge.
- **The robovac's card no longer shows an old error line during later cleans.** "PadSpan sent it home" stayed on the card until the Atlas was opened; the card now clears it as the Atlas does.
- **The card counts a clean's calibration points right when two readings were taken on the same spot.** Two readings a few millimetres apart counted as two points where calibration had one, and taking one back out could take the other with it.
