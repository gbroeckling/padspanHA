# How a spot was found, and fixes for the robovac card and power teams

### Fixed
- **A team of plugs no longer says its lights have not answered.** Lights that are only on or off never report a brightness, so a team waited for one forever and sent them on again every minute. On now counts as the answer.
- **The robovac's card says when its beacon readings add nothing to calibration.** A line at the top says the level was never picked, or that the last cleans added no points, and where to see why.

- **Screens say how a spot was found.** Every device said "Calibrated" with a percentage, even when calibration had nothing to do with it. The percentage now shows only for a match with your calibration points; otherwise it says the spot comes from what the receivers hear, and "Floor unsure" when the two disagree.
- **The robovac makes as many calibration stops as its 30 % allows, on every setting.** A fixed 3 or 8 on top of it always won.
- **The robovac's card counts what its map has really sent PadSpan:** rooms, rugs, furniture, obstacles and photos.
