# What the robot found

### New
- **What the robot found, on the robot vacuum's card.** While the Beacon improvement program is on, PadSpan compares where the robot really was with what each receiver heard there and with your map, and lists what looks wrong in plain words, each with how sure it is:
  - receivers placed somewhere other than where their readings put them;
  - receivers far weaker than their distance allows, everywhere or on one side;
  - receivers that never hear the robot near where they are drawn, or catch few of its packets;
  - floor the robot drives that no room covers, or just past a room's edge;
  - calibration points named for another room or matching spots far away. These are listed by id only, never changed.
  - Each finding has Show me and Ignore. A receiver's place can be applied, with Undo. A finding needs enough readings before it is shown, and it is off until the Beacon improvement program is turned on.
- **Doors and openings from where the robot goes.** Where the robot crosses between two rooms, the card asks: a door (usually open or usually closed), an open space, or a wall? It also asks where the robot goes through a wall PadSpan has, and where it never uses a door PadSpan has between two rooms it cleans. An answer changes only the walls PadSpan uses for positioning, after a backup and with Undo:
  - "Door, usually open" cuts the opening out of the wall;
  - "Door, usually closed" adds a door;
  - "Open space" keeps both rooms but stops treating the line between them as a wall. Rooms are never merged by themselves.
  - Two answers that changed the same wall are undone newest first.
