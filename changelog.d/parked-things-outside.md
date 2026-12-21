# Parked things outside show as Outside

### New
- **Parked things outside show as Outside (Settings → Tracking → Positioning Choices, off by default).** A car's tag parked in the driveway is heard only faintly through the walls. PadSpan already knew it was outside, but with no receiver outdoors to name a place, it still showed the car in the nearest room inside. With this on, a beacon or tag nobody carries (an iBeacon, an Eddystone beacon, a Tile, a SmartTag, an AirTag and the like) that PadSpan finds outside is in your Home Assistant area called Outside (when that area is on an outdoor floor), or in no room if you have none; its area sensor and tracker then read `Outside`, and it is no longer drawn inside the house. Phones, watches and earbuds are placed exactly as before, yours or a visitor's, and so is anything linked to a person in Home Assistant: in a pocket they can sound just as faint from inside. A device PadSpan can't tell is a tag is left as it was too. When a tag comes back in, it goes to its room as usual.

### Changed
- Nothing changes while it is off, as it is in every house until you turn it on.
