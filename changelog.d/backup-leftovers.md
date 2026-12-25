# Map delete and robovac Undo backups: what they keep

### Changed
- **The backup before a map is deleted says what it brings back.** It holds calibration with that map's points. It does not hold the map, so a restore brings those points back with no plan to show them on. Its note in Backup & Restore says so.
- **Calibration's backups: the 3 newest are kept.** Every press that changes calibration points takes one first, all in one list: Clear on a map, Clear all, a receiver swapped, relearned or reset, a room walk or a LiDAR walk, removing beacons' automatic points, a Radio verifier change, deleting a map with calibration points on it, and the Undo of a robovac clean or run. PadSpan keeps the 3 newest of these, and also each one that an Undo still on offer needs. So three such presses later, an older one is gone. To keep it longer, choose Create Backup in Manage → Data → Backup & Restore before you go on. The manual's backup chapter says the same.
- **A clean's points that turn out not good keep their backups apart.** The backup made before they come out now has a place of its own, keeping 3. It shared the clean's place, so the backups from before each of the last three cleans lasted only one and a half cleans. The backup file can hold up to 3 more copies of calibration, only in a house where this happened.

### Fixed
- **A double-clicked Delete on a map made two backups.** The dialog's delete buttons are off while one runs, and two deletes of one map never run at the same time.
- **A map could be deleted while PadSpan was still loading calibration.** Its points then stayed on a map that is gone. Now the panel says PadSpan hasn't finished loading and to try again in a minute.
- **The report counted a clean's points as taken out without a backup when none went.** It counts them only when points really went.
- **A backup made while Home Assistant shuts down was called failed.** Home Assistant writes it as its last step, so PadSpan could not read it back yet. It said the backup failed and counted a clean's points as taken out without one. Now it sees the backup waiting to be written. Two backups made during one shutdown are both kept; the second used to replace the first.
