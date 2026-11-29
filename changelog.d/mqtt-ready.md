# MQTT publishing waits for Home Assistant's MQTT

### Fixed
- **MQTT publishing no longer fails over and over while Home Assistant's MQTT is down.** With experimental MQTT publishing on, every labelled device was tried on every update even when Home Assistant's MQTT wasn't set up or couldn't reach its broker, and each try failed (one house counted over 100,000 in a day). PadSpan now waits until MQTT is connected again, then publishes as before.
- **The opt-in usage report counts MQTT publishing** where it is on: rounds that reached the broker, rounds skipped while Home Assistant's MQTT was down, the first round after it came back, and why a publish failed (Home Assistant refused it, a topic or payload, or something else). Counts only, never a topic, a device or a room.
- **A wall's ⋯ list keeps its Audio line.** 0.38.306 took the whole line away on a wall, not only its Set up › link, so a wall couldn't turn Audio on or off for itself.
