# Room scans from an iPhone made simpler, and a scan's DXF drawn as walls

### New
- **Scan this room with your iPhone.** When PadSpan is open on an iPhone or iPad and one of your Apple devices has LiDAR (an iPhone 12 Pro or newer Pro, an iPad Pro from 2020 on), "Scan this room with your iPhone 14 Pro" (or your model) comes first in the ways to get a plan, and in Mapping → Upload for an indoor floor that has no plan yet. It starts the step-by-step guide on that floor. Everyone else sees the same screens as before.
- **The guide names an app and its buttons.** Instead of "search the App Store", the scan steps name OpenPlan3D, a free room-scanning app, with a link to it and its exact steps: Start Scanning, then the ↑ button on the finished scan, Export CAD Drawing (DXF), Save to Files. Any other RoomPlan app works too if it exports USDZ, RoomPlan JSON or DXF.
- **Back where you left off.** Leave PadSpan to install the app or to scan, and opening PadSpan again within two hours brings you back to the next step, with the floor you chose. Once the scan is in, or you close the guide, the reminder is gone.

### Changed
- **The scan step takes DXF.** The scan file can be a .dxf as well as a .usdz or .json, and its words say so.
- **A scan starts on an indoor floor.** Outdoor floors are left out of the scan offer, and the scan step starts on the floor you pressed it for, or else the first indoor floor.
- **Scanning wording for any app.** The steps no longer promise a whole floor in one scan. You scan one room at a time, and walk on into the next room if the app lets you.

### Fixed
- **A scanned room drawn from its walls, not its furniture.** A DXF whose layers say what they hold (walls, doors, windows, furniture, as OpenPlan3D, Polycam and CAD drawings name them) is now drawn from its walls alone. Doors and windows become openings in the wall instead of swing arcs drawn like walls, furniture shows as faint boxes, and the room is taken from the walls. The first real scan read as 196 "walls" with a bed as its room; it now reads as its 6 walls, 4 doors, 4 windows and the room itself. A DXF without such layers reads exactly as before.
- **The phone's bottom bar can't be covered.** On a phone, the guide card in Mapping → Layout sat over the bottom bar, so taps on Mapping, Calibration and More did nothing until it was closed. It now sits above the bar.
