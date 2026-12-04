# Every room on the robot vacuum's card

### New
- **The robot vacuum's card lists every room.** Under Full house, the Atlas's robot card and the robot's full card now show a button for each room the robot can clean from PadSpan, sorted by name: its own rooms where its map has them, otherwise your rooms on the floor it is linked to, or your rooms that are Home Assistant areas for a robot cleaned through Home Assistant's room cleaning. Nothing to set up. Each room asks first ("Start cleaning Kitchen?") and starts the way a saved preset does, with the same charging-on-its-dock rule. Your saved presets follow the rooms. A preset of just one room, named the same as that room's button, isn't listed twice on the card, but it stays in Cleaning presets; with many rooms, the buttons scroll inside the card. Two of the robot's rooms in one of your rooms show the robot's own names too, such as "Den (Den 2)".

### Changed
- **A room the robot no longer has is refused.** If the robot's map changed since the card was drawn (a room gone, renamed or renumbered, or another of its maps picked), pressing that room says so and cleans nothing, never another room. The card then reads the robot's rooms again at once.
