# What stands in a room moves with it

### New
- **Things in a room you reshape or move stay inside it.** Save a changed room in Mapping → Layout and what stands in it moves with it: receivers, lights and sensors (motion sensors too), fixed beacons, signal walls, sub-zones, Live Aboard's furniture and calibration points. Across and up and down, each keeps its distance to the wall nearest it, so a lamp by the left wall stays by the left wall and nothing ends up outside the room. If the room gets too small for that, each keeps its share of the way across. Before saving, PadSpan says how many things move and how many are calibration points; those move only after a backup of calibration, and a button under Save corrections puts them back. Points from the robovac's own map, things in other rooms and on other floors, and what you dragged yourself in the same edit stay where they are. A house where nobody changes a room sees no change.

### Changed
- **A moved plan's offer (Mapping → Library, "This plan was moved"):** everything given on the plan still goes to its same spot on the picture, whatever kind of thing it is, so what stands in a room stays in it. What stands in no room goes too when that plan is the only one of the floor there. Live Aboard's furniture can now be ticked. A room scan's correction moves things the same way, and when you pick the scan's outline for a room, what stands in it then keeps its distance to the nearest walls of that outline.

### Fixed
- **A receiver in a room not traced on the plan no longer leaves its room** when the plan is widened. Before, on a floor with one plan, such a receiver went with the picture (x 8.0 to 10.6 m in the review's case) while its room and the room's light stayed.
- **A moved plan's offer no longer moves calibration points a second time.** After a room scan corrected the plan, the open offer still listed its points and would have moved them again, to spots that were neither where they were nor where they are. Every kind of thing, points too, is now offered only while it stands where it stood when the plan was moved. An offer made by an older version lists no calibration points.
