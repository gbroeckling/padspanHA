# The robot's own settings in groups

### Changed
- **The robot's own settings come in groups.** Under the robot's map, the card used to list every setting its Home Assistant integration has (93 on a MOVA P10) in one long list. Now there is one button per group with its count: Cleaning settings, Mopping, Dock & station, Obstacles & camera, Sound, Do not disturb, Maintenance, Map, Rooms and Other. A tap shows that group, a second tap closes it, and each screen remembers the last one opened. Rooms lists each room's settings under the robot's own name for that room.
- **Grouped the same way for every robot.** The groups go by Home Assistant's own English keys for each setting, so a Roborock or Ecovacs set up in German or another language sorts the same as one in English. A robot's own name never counts, so "Robot Mop" doesn't put everything under Mopping, and a Valetudo robot's random name (like ModernQuietHedgehog) doesn't either.

### Fixed
- **Start fast mapping asks first.** Pressed from the robot's settings, it skipped the checks Map this floor makes (the robot charging on its dock, with enough battery). It now asks first. The robot's map and room-name settings ask before they change, and they no longer show on wall screens.
