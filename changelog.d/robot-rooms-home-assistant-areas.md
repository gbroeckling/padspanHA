# A robot's rooms and your areas in Home Assistant

### New
- **Tie a robot's rooms to your areas from its card.** On a robot that cleans rooms through Home Assistant's own room cleaning (a Roborock, an Ecovacs, a robot running Valetudo over MQTT and the like), Home Assistant cleans one of your rooms only through the robot's rooms tied to it there. Where some of the robot's rooms aren't tied yet, its card now lists them under **Cleaning presets**, each matched to your area of the same name (or, with its map imported, to the room its map puts it in). Untick any that's wrong and press **Tie them in Home Assistant**: it asks once more, listing every tie, and only then saves them in Home Assistant, the same way Home Assistant's own area settings for the robot do. Ties already there are kept. If Home Assistant is already warning that the robot's rooms have changed, that warning stays until you check the ties in Home Assistant.

### Fixed
- **Room buttons only for rooms the robot can clean.** On those robots, the room buttons and the preset editor offered every room that's also a Home Assistant area, even one none of the robot's rooms is tied to, and pressing it was refused. They now list only the rooms that are tied.
- **Advice that can work.** A clean refused because a room has none of the robot's rooms tied to it used to say to match each of the robot's rooms to an area, which can't help a room the robot has no room of its own for. It now says to tie them on the robot's card or in Home Assistant, or to leave that room out.
