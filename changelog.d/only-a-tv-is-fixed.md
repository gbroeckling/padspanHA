# Only a TV is fixed

### Fixed
- **PadSpan no longer learns from beacons as if they stood still.** PadSpan took calibration points by itself from any pinned beacon, and until 0.38.278 placing a beacon pinned it. So keys, phones, tags and cars were recorded at one spot while they were somewhere else, and those points pulled live positions, the radio model, the fingerprints and PadSpan's own tests the wrong way. Now only a pinned TV adds points by itself, because only a TV stays where it is. The points PadSpan took from anything else are no longer used. Points you took yourself with a beacon in your hand count as before.
- **Nothing is deleted.** Calibration, Model, Signal vs distance says how many points are left out. Cleanup no longer asks you about them.
- **Adaptive Learning no longer learns from a pinned beacon that isn't a TV.**
