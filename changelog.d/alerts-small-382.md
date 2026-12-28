# Small fixes to alerts and Walk a room

### Fixed
- **A phone gets one message per alert or alarm.** Home Assistant knows a phone by two names: its notify entity and the Companion App's service for it. When both were among the places (a house still waiting for its save, or saved with Save now), the phone got every alarm twice. Now each phone is told once, and PadSpan asks Home Assistant which names are the same phone. Nobody new is told and nobody stops being told.
- **Walk a room stays as you set it.** Turning Walk a room on or off before PadSpan's one-time "Walk a room on by default" had run (it runs when calibration first loads) could be undone by it. Now a press of the switch counts as your choice, and the one-time default never runs over it.
