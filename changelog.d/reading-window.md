# How long a temperature stays shown

### New
- **Choose how long a temperature, humidity or air reading stays shown.** Settings → Atlas → Atlas — Mapped Light Control: "Show a temperature, humidity or air reading for this long after it was last given", 1, 2, 4 or 6 hours. The Atlas, Live Aboard and the room card's temperature line go by it alike, and an open page follows within two minutes. It stays 1 hour unless you pick longer, so nothing changes until you do. A longer time suits sensors that only send when their number changes, as many Zigbee ones do.

### Fixed
- **An old reading no longer shows as new after Home Assistant restarts.** A restart renews the time on every state it brings back, so a sensor dead for weeks showed its last number for the next hour. Where a device has its own "last seen" sensor turned on (Zigbee2MQTT and Z-Wave JS leave it off unless you turn it on), a reading now counts as given no later than that time. The bridge's own clock is never trusted as it is: PadSpan learns how far it is off from the devices it hears, so a bridge whose clock runs behind does not hide live readings. A last-seen time only ever makes a reading older: it never keeps one shown.
- **The room card's temperature and humidity line no longer shows a dead sensor's number.** It takes only the readings the map shows, by the same rule, and shows a dash when none of them is current.
