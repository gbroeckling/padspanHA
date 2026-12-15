# Beacons that send the same id are told apart

### Fixed
- **Beacons from one pack are separate devices.** Beacons nobody has set up all send the same iBeacon id, and PadSpan showed them as one device that jumped from room to room and passed its signal on to the ones you had named. Each is now a device of its own, with its own readings, room, position and history, once PadSpan has heard two of them at the same time for ten minutes, or at once if you have named two of them. It stays that way when only one is at home, and after a restart.
- **Names, follows, pins and sensors stay with their beacon.** What you had set on the one merged device goes to the beacon that has no name of its own. If that is the wrong one of the pack, rename it.
- **A phone that changes its Bluetooth address stays one device.** For up to a minute at each change, a phone that sends an iBeacon could show as two devices and leave an extra one in the list.
