# Parked things outside show as Outside

### New
- **Parked things outside show as Outside (Settings → Tracking → Positioning Choices, off by default).** A car's tag parked in the driveway is heard only faintly through the walls. PadSpan already knew it was outside, but with no receiver outdoors to name a place, it still showed the car in the nearest room inside. With this on, a beacon or tag not linked to a person in Home Assistant (an iBeacon, an Eddystone beacon, a Tile, a SmartTag, an AirTag and the like) that PadSpan finds outside is in your outdoor area (an area such as Outside or Garden on an outdoor floor), or in no room if you have none: its area sensor and tracker then read `Outside`, its history and Follow alerts say it went Outside and came back from there, and it is no longer drawn inside the house. Phones, watches and earbuds are placed exactly as before, yours or a visitor's, and so are guest tags, the robovac's own beacon and anything linked to a person: in a pocket a phone can sound just as faint from inside. A device PadSpan can't tell is a tag is left as it was too. With Things keep their room set, a parked tag keeps its hours like any other thing. When a tag comes back in, it goes to its room as usual.

### Changed
- Nothing changes while it is off, as it is in every house until you turn it on.
