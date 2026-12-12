# Unreadable pins remove nothing

### Fixed
- **Calibration → Model → Remove them** does nothing when PadSpan cannot read which beacons are pinned. Before, a failed read counted as "nothing is pinned", and the button would have offered every pinned beacon's automatic points for removal. No house is known to have met this.
