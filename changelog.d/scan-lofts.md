# Lofts found in a room scan

### New
- **A room scan finds the lofts over an open room.** Export the scan from OpenPlan3D as its Full Dataset ZIP and give PadSpan that ZIP: it reads the scan inside it with every height. Where the heights show a loft (a railing up high, walls standing on it, its own floor, walls lower under it than beside it), the scan's row in Mapping → Library says so. Review the lofts draws each one over the scan with its open edges and says how high its floor is; check that with a tape. Keep puts it in the house after a backup: a room on the floor at its height, placed where the scan lies, its open edges as Open (Loft) walls with a railing where the scan saw one, and the room below given its full height. Not a loft sets it aside, and Undo takes either back. Keep waits until the scan is lined up with its plan and there is a floor at the loft's height; PadSpan never adds a floor. Nothing is written until you press Keep, and a scan with no loft shows nothing new.

### Fixed
- **A Full Dataset ZIP is read as the scan it holds.** Any ZIP was taken for a USDZ, so OpenPlan3D's Full Dataset ZIP was refused with "use the app's room mode". Now a ZIP with a room.json in it is read by that file; a USDZ reads as before.
