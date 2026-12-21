# Parked things outside show as Outside

### New
- **Parked things outside show as Outside (Settings → Tracking → Positioning Choices, off by default).** A car's tag parked in the driveway is heard only faintly through the walls. PadSpan already knew it was outside, but with no receiver outdoors to name a place, it still showed the car in the nearest room inside. With this on, a device nobody carries that PadSpan finds outside is in your Home Assistant area called Outside (when that area is on an outdoor floor), or in no room if you have none; its area sensor and tracker then read `Outside`, and it is no longer drawn inside the house. Anything linked to a person in Home Assistant, a phone most of all, is placed exactly as before: in a pocket it can sound just as faint from inside. When a thing comes back in, it goes to its room as usual.

### Changed
- Nothing changes while it is off, as it is in every house until you turn it on.
