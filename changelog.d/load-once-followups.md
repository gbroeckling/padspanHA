# Calibration's start and the refusal words, made exact

### Changed
- **"Walk a room" on by default and the automatic-points choice are made at the start again, as in 0.38.378.** In the last betas they could be made later in the run, by the Calibration page's own load after the start could not read calibration. Now that waits for the next start.
- **Compute model, pressed in the first seconds after a start, shows the forest's accuracy again.** With "Random Forest" positioning the press trains the forest first, as 0.38.378 did, instead of answering without its accuracy.
- **Health's "Floor Transition Learning" line says the one reason it is off.** With databases suspended it no longer asks you to turn on Adaptive learning when it is already on.

### Fixed
- **Guest tags and Tell a person load their file once.** Two first uses at the same moment could each read the file, and the second read could undo a change made in between.
- **A store that failed to load says so the same way everywhere.** The scan, loft and stair cards, and a few settings, robovac and key refusals, said "PadSpan hasn't finished loading. Try again in a moment." even when the store had failed to load at the start. Now they say to restart Home Assistant, as the alerts and Who's where already do. While PadSpan is really still loading, they still say to try again.
- **The first seconds after a restart no longer say your Follow alerts or device names could not be read.** Before PadSpan has registered its commands, Home Assistant answers "unknown command". The card now says it is still reading and tries again in 5 seconds.
- **A tablet that failed to fetch one small panel file no longer keeps saying "Reading your alerts" for good.** The panel asks for the file again every 30 seconds until it arrives. Who's where still shows without it.
- **A browser's own error is no longer called a lost connection.** Only Home Assistant's own lost-connection errors are.
- **Who's where reads the names again after Track,** also when a read of them was already on its way.
- **An alert's rooms mean the same on the server as in the form.** A hand-edited alert whose rooms are not a list now alerts for every room, as Follow and Manage show it. Before, a single room name was matched letter by letter, and a number stopped that alert's room changes.
- **German:** notices of the house (guests, Vacation Mode, the robovac's beacon) are "Meldungen" in the manual and the panel, Follow's are "Hinweise". The privacy chapter says how to stop alarms going out.
