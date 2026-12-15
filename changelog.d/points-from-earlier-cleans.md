# Calibration points from the robovac's earlier cleans

### New
- **Look for points in earlier cleans, on the robovac's card.** Before 0.38.352 PadSpan could wrongly decide that the tag had fallen off during a clean, and then none of that clean's readings became calibration points. The readings were kept. The card now judges them again by today's rules and lists each clean with how many points it has to give. You add them one clean at a time, only where you know the tag stayed on. Calibration is backed up first, your own points stay as they are, and each clean gets its own Undo.

### Fixed
- **Undo for a clean's calibration points is still there after a restart.** The list of which points came from which clean was saved but not read back, so after Home Assistant restarted the robovac's card no longer showed the clean or its Undo. The points themselves were never lost. Every clean with points in calibration now keeps its Undo, not only the newest five.
- **A receiver you set aside or reset stays out.** A robovac's reading from before you set a receiver aside on the Cleanup card, or cleared it with Radio Reset, no longer brings that receiver back into a new calibration point.
