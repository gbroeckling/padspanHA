# The Overview's floors follow Gap, and open screens follow each other; the Overview's maps are the Tilted map and the Flat map

### Changed
- **The Overview's maps have plain names: the Tilted map and the Flat map.** The stacked floors drawn at a slant, called the 3D map until now, are the Tilted map; the view from straight above, called Overhead or 2D Map Mode, is the Flat map. The toolbar buttons say ▣ Flat map and ◈ Tilted map, Settings → Appearance calls the switch Overview map, and Calibration's Tune and Beacons, the help and the manual use the same words. "3D" is kept for the Atlas's 3D house, Live Aboard. Nothing you set changes.
- **Mapping's 3D Stack tab is called Line up floors**, and its Stack Level column is Floor level. Every hint that pointed to 3D Stack now points to Line up floors.

### Fixed
- **Gap and L/R move the Overview's floors, with Outdoor on or off.** The map kept the spacing it was opened with: moving Gap only thickened the floor slabs and changed the margins, and the floors jumped to the new spacing the next time the screen was drawn again (turning Outdoor on or off, or Save), a low Gap piling them on top of each other. Now the floors move with the slider over its whole range, and the top floor is no longer cut off after a change.
- **A device followed on one screen shows on every open screen, and a Follow elsewhere no longer undoes it.** Each screen read the followed list once and sent its whole copy back with every Follow, Unfollow or Delete, so a screen opened earlier (a wall screen, a phone) dropped what another had followed. Now each screen takes the list with its settings every 30 seconds, and a click changes only its own device on the server.
- **People in building keeps counting on an open Overview.** It was read once when the Overview opened; it now follows within 30 seconds.
- **The flat map shows new devices without a reload.** It was drawn once and never again until a click; it is now drawn again every 20 seconds.
