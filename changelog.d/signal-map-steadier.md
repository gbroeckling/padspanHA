# The map of the signal, steadier for slow beacons

### Fixed
- **A beacon that sends only every 20 to 30 seconds no longer goes back and forth between two places** with "Follow devices on a map of the signal" on. The map keeps its place until the beacon is heard again, for up to a minute, and a device changes floor on it only after two sure looks in a row.
- **A robovac stuck or paused for hours** no longer makes PadSpan work out the map again every ten minutes, and a receiver with a signal adjustment no longer puts a pinned beacon's old points into it.
