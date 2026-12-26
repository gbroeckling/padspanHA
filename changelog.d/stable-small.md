# No bug-report warning at the first start

### Fixed
- **No warning asking you to report a bug at the first start after the update.** On Home Assistant 2026.9 and newer, the one-time move of phones' devices to their PadSpan IDs asked Home Assistant which device holds an id the old way, and Home Assistant logged a warning telling you to report a bug to PadSpan. It now asks the way Home Assistant wants from 2026.8 on, and the old way only on older versions. The move itself is the same: entity ids, names and history stay, and a second start changes nothing.
