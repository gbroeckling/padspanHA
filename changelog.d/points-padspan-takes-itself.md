# PadSpan is moving away from calibration points it takes by itself

### Changed
- **A new installation no longer takes calibration points by itself.** While a beacon was pinned on the map, PadSpan added a point from it every ten minutes or so, without checking that the beacon was there (Beacon Tune's Auto-Cal). A calibration point should be a spot where somebody stood with a beacon, so Auto-Cal now starts off, and stays off in a house that never had such a point.
- **A house that has these points keeps every one, and nothing about its positions changes by itself.** Calibration tells an administrator once how many there are and what they are, with Stop new ones and Leave it on.
- **Beacon Tune always takes the one 60-second reading of a beacon you place or drag**, whether Auto-Cal is on or off. It used to be skipped with Auto-Cal off.

### Fixed
- **Auto-Cal off now really is off.** With Adaptive Learning on, PadSpan went on adding points from pinned beacons, and saving a map could add one too.
- **The usage report no longer calls Auto-Cal switched on where nobody ever chose it.**
