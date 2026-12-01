# The robot's saved map, kept

### New
- **Your robot's saved map is backed up on the robot.** Once you name its rooms from the robot's card, PadSpan backs its saved map up on the robot (MOVA, Dreame and other robots through the Dreame integration). The card's Set up step shows which saved map is lined up with your floor, when it was last backed up, and a Back up now button.
- **Restore first when the robot shows another map.** If the robot shows a different map from the one lined up with your floor, or its map has moved, the card says so and offers to restore your map from the robot's newest copy. It asks first, and only works with the robot on its dock. Lining a new map up again is the second choice.
- **Map this floor lines the new map up from the dock while the robot maps.** A robot that maps again often makes its new map turned or moved. During a mapping run started from the robot's card, PadSpan now lines the new map up from the robot's dock, so the robot's place on your maps, the beacon readings and the walker stay on your floor while it maps. Your rooms are kept. The card says how far the map was turned, so you can check it with Re-fit. Mapping runs started anywhere else are left alone.

### Changed
- **PadSpan remembers where the robot's dock is and which way it faces.** It keeps this with the map link and checks it before each run, along with the map, its rooms and the floor it has reached. Links made earlier pick it up the next time the map checks out.
- **Map again over a saved map says what's kept.** The question now says whether the map is backed up and that PadSpan lines the new map up from the dock.

### Fixed
- **Beacon readings count only when the map check passed.** A reading taken during a run whose map check failed in the end is no longer scored, even if it looked fine when it was taken.
