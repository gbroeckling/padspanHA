# Robot vacuum: room location runs on Xiaomi and Roborock

### New
- **Room location runs, and so Find mistakes, on a Xiaomi or Roborock robot.** A Xiaomi robot through the Xiaomi Miio integration, and a Roborock (not a Q7 or Q10), are sent to each spot through Home Assistant once their map is imported from the Xiaomi Cloud Map Extractor camera and lined up with your floor. PadSpan reads where the robot stands from that camera, which reads the robot's map from Xiaomi's cloud about every 5 seconds. A run starts only while the robot is charging on its dock, and PadSpan asks you once before the first one. On its way to a spot Home Assistant calls the robot "cleaning", so PadSpan reads the robot's own status word instead, and a run never takes the trip for someone else's clean. **What works with this robot** links the extractor until its map is imported. Not yet tried on a real Xiaomi or Roborock.

### Changed
- **Rooms cleaned through Matter or Electrolux are counted under those names** in the opt-in usage report, not as "other", so it shows which integrations clean rooms in real houses.
