# Calibration points from the robovac's earlier cleans

### New
- **Add points from earlier cleans, on the robovac's card.** Before 0.38.352 PadSpan could wrongly decide that the tag had fallen off during a clean, and then none of that clean's readings became calibration points. The readings were kept. This button judges them again by today's rules and adds the good ones. It asks first, backs up calibration, leaves your own points as they are, and gives each clean its own Undo. The button shows only while there are such cleans.

### Fixed
- **Undo for a clean's calibration points is still there after a restart.** The list of which points came from which clean was saved but not read back, so after Home Assistant restarted the robovac's card no longer showed the clean or its Undo. The points themselves were never lost.
