# The robot's card sets it up from start to finish

### New
- **Line the robot's map up with your floor from its card.** The Set up section on the robot's card now has its own line-up step, between Map this floor and Name the rooms, so you no longer need Mapping → Layout for it. Press **Line it up with your floor** and PadSpan tries every floor that has rooms. When it's sure of the fit, it links the robot right away and offers **Undo**. When it isn't, it draws the robot's map over your rooms, shows where each of the robot's rooms lands, and waits for **Link it**. A house with no rooms drawn yet can make the floor from the robot's map instead. Mapping's own import is still there for lining it up by hand.
- **After Map this floor, the line-up happens by itself.** Once the robot is back on its dock with its new map saved, PadSpan lines it up with your floor without a press, if it's sure and it agrees with the line-up it made from the dock during the run. Otherwise the card shows the fit for you to check.
- **The first clean after setup takes several beacon readings.** PadSpan now learns the floor the robot can reach from its saved map as soon as the map is lined up, instead of waiting for a clean to drive it. A robot that was already linked gets this once, on its next clean. The usual rules stay: no reading next to walls, the dock or the stairs, and at most 30 % added to a clean.
- **Beacon readings as a setup step.** Where the robot can take them, Set up ends with the Beacon improvement program's On/Off and what it costs.

### Changed
- **Set up shows its steps in order, with the next one named.** Each step is marked done (✓) or next (→), and the card says what to do next at the top: map the floor, line it up, name the rooms, back up the map, beacon readings, presets.
- **A map the robot hasn't saved is no longer lined up from the card.** A robot that hasn't saved its map makes a new one on every run, often turned, so the line-up step waits for the saved map.
