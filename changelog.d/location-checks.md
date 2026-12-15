# PadSpan checks itself every day

### New
- **PadSpan now measures how often it is right, every day.** Once a day it holds its own answers against things whose spot is really known at that moment: the robovac's tag on its dock and at its stops in a clean, and your own calibration spots, each tested with the points around it left out. Right floor and right room are counted apart, with how far off it was, and about a year of days is kept (in PadSpan's backups too). It moves nothing, and beacons you carry, a TV or anything that merely stands still are never used as proof.
- **One line on the Overview when the checks aren't good**, for administrators in Advanced and Development: "Location checks: right floor 94 %, right room 81 %, 212 checks this week", with at most one thing to do about it and a button that goes there. Quiet while all is well; ✕ hides it for 7 days. A house without robovac readings and with fewer than ten calibration spots sees nothing.

### Changed
- **Adaptive Learning counts only where PadSpan is right.** It learns from PadSpan's own answers, so in a room PadSpan often gets wrong it learned the mistake and repeated it. Where the robovac's checks say a room is often wrong, what was learned there no longer tips the room and nothing more is learned; Settings → Tracking says which rooms. Nothing learned is deleted, and it counts again once the checks agree. A room or a house without these checks works exactly as before.

### Fixed
- **A dock reading counts only while the robovac is on its dock.** One taken after a clean went on when the robovac set off again, and was scored as if it had stayed put.
