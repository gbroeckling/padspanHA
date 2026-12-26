# How long a temperature stays shown

### New
- **Choose how long a temperature, humidity or air reading stays shown.** Settings → Atlas → Atlas — Mapped Light Control: "Show a temperature, humidity or air reading for this long after it was last given", 1, 2, 4 or 6 hours. The Atlas and Live Aboard go by it alike, and an open page follows within two minutes. The default is 1 hour, as before, so nothing changes until you change it. A longer time suits sensors that only send when their number changes, as many Zigbee ones do.

### Fixed
- **A sensor that has stopped no longer shows its old number as if it were given at a Home Assistant restart.** This works where a device reports a "last seen" time (Zigbee2MQTT and Z-Wave JS leave it off unless you turn it on): a reading then counts as given no later than that time, read on Home Assistant's clock rather than the bridge's own. It starts once PadSpan has seen any device on that bridge speak after the restart, and a bridge where only the stopped device has its last-seen time turned on is not covered.
