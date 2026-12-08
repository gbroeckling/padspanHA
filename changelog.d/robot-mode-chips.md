# Vacuum or mop, at the top of the robot card

### New
- **Vacuum, Mop or Vacuum + mop, at the top of both robot cards.** The robot's own Cleaning mode decides whether it mops, but it sat under Cleaning settings while "Mop extend: on" under Mopping read as mopping, so a room meant for the mop got vacuumed. Now both robot cards start with three chips, the one the robot is set to filled with a ✓; a tap sets it. For robots whose Home Assistant integration has such a setting: Dreame (and MOVA, Mijia, Trouver), Ecovacs, Valetudo over MQTT.

### Changed
- **Cleaning mode leads the Mopping group** of the robot's own settings, and every setting's options read in words ("Sweeping and mopping", in Home Assistant's own language where it has one) instead of their codes.
