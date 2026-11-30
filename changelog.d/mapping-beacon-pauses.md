# Beacon readings while the robot maps

### New
- **Map this floor takes beacon readings on the way.** With the Beacon improvement program on, a mapping run started from the robot's card can stop for 90 s at a spot or two, as a clean does. PadSpan listens to the tag on the robot there, and the robot's own Start carries the mapping on. The program's rules still hold: at most 30 % added to the run, only spots the robot has driven all round, and never one near its dock or a stair. A mapping run started anywhere else gets no pauses.

### Changed
- **A mapping run's map is checked again while it grows.** It starts from the dock, so PadSpan checks a minute later and up to five times before it gives up that run's readings. A clean's map is still checked once.
- **A mapping run that doesn't carry on after a reading ends that run's readings.** Later mapping runs then take no readings until you turn the program back on. Your cleans' readings carry on as before.
