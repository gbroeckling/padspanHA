# Pick several rooms on the robot vacuum's card, then Go

### New
- **Pick rooms, then Go.** On the robot vacuum's card, a tap on a room now picks it (it fills in green with a ✓) and a second tap lets it go. Once a room is picked, a **Go** button appears after the rooms ("Go · 3 rooms") and starts one clean of the picked rooms. PadSpan sends them in the order you picked them: a robot running Valetudo follows it, other robots may choose their own order, especially for zones or Home Assistant areas. The pick is kept only on that screen and clears when the clean starts, when the card closes or another robot's tab is picked, after 5 minutes without a tap on the rooms, or when the robot is seen cleaning. Only picked rooms are filled; Full house now has a green outline. If one of the picked rooms is no longer the robot's, nothing is cleaned and the card shows its rooms as they are now. While several rooms are cleaned, the card says "Cleaning Kitchen, Laundry · 42 %" or "Cleaning 3 rooms · 42 %". Works the same on the Atlas's card and the robot's full card, for every kind of robot that cleans rooms from PadSpan.

### Changed
- **Only Full house asks first.** Full house still asks "Start cleaning the whole house?". Go and your saved presets start on the tap: picking the rooms, or pressing a preset, is the deliberate act.
