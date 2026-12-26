# No bug-report warning at the first start; the room scan's plan correction in your language

### Fixed
- **No warning asking you to report a bug at the first start after the update.** On Home Assistant 2026.9 and newer, the one-time move of phones' devices to their PadSpan IDs asked Home Assistant which device holds an id the old way, and Home Assistant logged a warning telling you to report a bug to PadSpan. It now asks the way Home Assistant wants from 2026.8 on, and the old way only on older versions. The move itself is the same: entity ids, names and history stay, and a second start changes nothing.
- **Correcting a plan from a room scan speaks German, French and Dutch.** What the correction says when it can't go ahead or has a doubt (a poor match, a stretched plan, a room not traced, a line-up that can't be read, and about fifty more) came in English on every page. Each sentence now has its own id and is worded in the page's language; in English it reads as before.
