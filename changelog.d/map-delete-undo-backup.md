# A backup before deleting a map or a robovac's Undo

### Changed
- **Deleting a map with calibration points on it makes a calibration backup first.** This counts for both Delete and Migrate & Delete. If the backup can't be made, the map is not deleted and nothing changes. The panel says why. A map with no calibration points on it is deleted as before. If PadSpan can't change the map's points, the map now stays too, so a map is never gone with its points left behind.
- **A robovac's Undo makes a calibration backup first.** This counts for a clean's Undo on the robovac card and a room location run's Undo. If the backup can't be made, no point is taken out, the panel says why, and Undo stays offered.
- **Points from a clean that turn out not good get a backup of their own before they come out.** The backup from before the clean's first point doesn't hold them. If that backup can't be made, they still come out: readings known to be wrong never steer positions. The report counts it.
