# Robot vacuum map cameras read as Home Assistant holds them

### Fixed
- **A Dreame, MOVA or Xiaomi map camera now shows the robot live and brings its dock in on import; Xiaomi Cloud Map Extractor rooms come in with the map.** Home Assistant hands PadSpan these cameras' robot, dock and rooms as the integrations' own objects rather than the plain values its API shows, and PadSpan skipped them. The calibration walker, where it is on, now gets its points from these cameras too; they still go to the review pile only, never straight into calibration.
- **With the opt-in usage report on,** PadSpan counts, at most once a day, that a robot's map camera needed this and that a map camera gave the robot's place. Counts only, never a robot, a room or a position.
