# A Roborock's map through Roborock Custom Map

### New
- **Import a Roborock's map from Roborock Custom Map.** Roborock Custom Map (from HACS) gives a Roborock's map as an image entity, not a camera, so **Mapping → Layout → Import from a robot vacuum** never offered it. It's now in the list with the map cameras, and **Read camera** reads its picture, its scale and its rooms (rectangles, named as in the Roborock app) the same way. Its picture doesn't say where the robot is, so the robot isn't shown live on the maps from it, and the import says so instead of offering the live box.

### Fixed
- **A Roborock's card says what its map needs.** A Roborock through Home Assistant's own integration showed its map picture next to "Its Home Assistant integration has no map PadSpan can read". Its card now says its map needs Roborock Custom Map, with a link to it in HACS, and once that's installed, to import its map from it. Roborock's Q7 and Q10, which Roborock Custom Map doesn't read, still say there's no map PadSpan can read.
