# Adaptive Learning counts moves again

### Fixed
- **Adaptive Learning counts moves between rooms again.** Two of its own rules cancelled each other, so no move had been counted for a long time. A move now counts once the device has settled in the new room, so one that flickers between two rooms never makes that a usual move.
