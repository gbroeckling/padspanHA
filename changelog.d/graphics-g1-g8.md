# Live maps keep moving; lighter drawing

### Fixed
- **Live Tracker keeps moving people after a visit to the Overview.** Live Tracker draws its map with the Overview's own drawing, and both kept the routine that moves the dots in one shared place. Each Overview visit replaced it, so from then on Live Tracker's polls moved the dots on the Overview's map, which was no longer on screen, and people on Live Tracker stood still until a reload. Each map now carries its own routine, as do Who's where and People in building on the Overview, so no page can replace another's. Live Tracker in the Flat map form now updates too.
