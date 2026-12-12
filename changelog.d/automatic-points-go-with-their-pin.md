# Automatic points go with their pin

### Fixed
- **A beacon's automatic points stayed for good after it was unpinned.** A pinned beacon adds calibration points by itself, at the spot where it is pinned. When you unpinned it, those points stayed and PadSpan kept using them, though nothing said the beacon was still there. Now unpinning a beacon removes its automatic points with it, after a backup.
- **Points left by beacons unpinned earlier.** Calibration → Model shows how many there are, with **Remove them** (calibration is backed up first). Nothing is removed until you press it, and the points you collected yourself are never touched.
- **A point moved on the Cleanup card was still drawn at its old place** on Calibration's maps. It is drawn where it now is, and so is one put back with Undo.
- **Cleanup's fingerprint check before a change** now matches points the way live matching does.
- **A robot reading that became a calibration point was counted twice** in PadSpan's own test, on the Cleanup card and in the receiver check.
- **A receiver with no calibration reading yet** is read at your house's usual signal strength, like the other receivers.
- **In a house with too few spots to test**, the signal lines are worked out again when its points change.

### Changed
- **The carried-off guess from 0.38.333 is gone.** PadSpan no longer judges from a pinned beacon's signal whether it was carried off, and Cleanup no longer lists a pinned beacon's automatic points.
- **Keep it and It's placed right on the Cleanup card have an Undo**, under Your changes, like every other change there.
