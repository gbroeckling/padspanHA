# Calibration, receivers and the robot now work as one: a better radio model, a robot calibration slider, and a Cleanup card

### New
- **A better radio model, tested on your own house.** Live positions depend on how far away each receiver's signal means. PadSpan used to draw one line per receiver through every beacon at once, strong and weak together, and in some houses most receivers ended up with no usable line. Now each beacon has its own strength, and a beacon that sat at a spot counts as one look at it. PadSpan tests both ways on your calibration spots and uses the new one only where it clearly does better in your house. No calibration point is changed.
- **It keeps itself up to date.** The model is worked out again a minute or two after calibration, a receiver or a wall changes. Before, it waited until somebody pressed Compute Model or opened Health.
- **Calibration from the robot is a slider: Off, Light, Medium or Heavy.** It decides how much each room location run, and now each Beacon improvement program reading, adds to calibration. Your earlier choice is carried over. Apply to earlier runs is still there, with its backup and Undo.
- **Cleanup, a new card on the robot's card and in Calibration.** It lists points the robot's readings have contradicted at 4 spots or more, and receivers that seem placed in the wrong spot or changed since you calibrated. You choose what happens, one at a time: the card first says what the change does to positions over the whole house, backs up, and can undo it.
- **Beacon fell off.** When the tag comes off the robot, its card says so, the robot button on the Atlas flashes, and your alert phones are told once.

### Changed
- **Portable beacons are used as portable.** A pinned beacon that is carried off adds no calibration points until it is back at its spot. Its points stay good for the place it sat at.
- **What the robot found, Find mistakes and Cleanup name the same receivers.** They used to have separate checks that could disagree. Receivers and suspected points are now changed in one place, Cleanup.
- **The robot's room corrections start again when positions change for good** (a receiver moved, a wall drawn, a new radio model), so nothing is corrected twice.
