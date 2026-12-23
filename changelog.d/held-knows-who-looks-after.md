# A device with an alert keeps its room

### Fixed
- **A room-change alert on a device you never named is sent after a quiet spell.** You can set an alert in Manage on any device. If that device was not named or followed, PadSpan forgot its room after a minute without hearing it, so its next move came "from nowhere" and no alert went out. Next to a busy street (#91) it was also left out of the live list after 15 minutes. PadSpan now asks one question everywhere, "does someone look after this device?", and an alert counts. (#91)
- **The same goes for everything else you set on a device.** The robovac's own tag, "this is me" on Locate, who carries what, an arrive or leave rule, a height, a look in Live Aboard and a guest tag now count too. Such a device is never left out of the live list in a big crowd. It is never merged with another device on a guess. It stays in the history past the usual expiry, and Lost & Found keeps where it was last.
- **A shared iBeacon id that is told apart takes the device's height with it.** Before, it took the other settings but left the height on the old id.
