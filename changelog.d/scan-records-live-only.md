# Room scans: a deleted scan stops deciding, storeys match by height, presses do what the card showed

### Fixed
- **A room scan whose plan you deleted no longer decides anything.** Its record is kept, and the place's card lists it as history. But it is no longer part of the place, Floors stacked no longer reads it, and a later scan is no longer lined up on where it once stood. Delete a wrong scan and it is gone from every decision. Restore a backup with its plan and it counts again.
- **Adding the same scan file again asks which storey to draw.** After you delete a scan's plan, the storey you picked for it is no longer reused without asking. When two scans of one file still on the house disagree, you are asked too.
- **A scan's storeys go on the right floors.** A storey with nothing to draw, such as a chair the phone caught on the stairs, no longer counts. A scan of the kitchen and the bedroom puts the bedroom on the floor above, not two floors up. Where the scan measured how high each storey is, that height decides the floor, and where it didn't, the order of the storeys does. Two storeys of one scan never go on the same floor: the one nearer in height gets it, and you are asked where the other goes.
- **Floors stacked weighs every scan of both storeys.** It used to go by the oldest scan alone. Scans that agree give the newest one's move. Scans that disagree move nothing, and the card asks you to check first.
- **Move, Undo and Take do only what their card showed.** If the house changed after the card was shown, for example a scan was lined up again, the press changes nothing. The card says so and shows what it says now.
- **Floors stacked updates when the house changes.** It now checks again whenever Mapping reloads the house, for example after you line up a scan.
