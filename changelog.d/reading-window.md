# How long a temperature stays shown

### New
- **Choose how long a temperature or humidity stays shown.** Settings → Atlas → Atlas — Mapped Light Control: "Show a temperature or humidity for this long after it was last given", 1, 2, 4 or 6 hours. The Atlas and Live Aboard go by it alike, and an open page follows within two minutes. It stays 1 hour unless you pick longer, so nothing changes until you do. A longer time suits sensors that only send when their number changes, such as many Zigbee ones.

### Fixed
- **An old reading no longer shows as new after Home Assistant restarts.** A restart renews the time on every state it brings back, so a sensor dead for weeks showed its last number for the next hour. Now, where a device has its own "last seen" sensor (Zigbee2MQTT's last_seen, Z-Wave JS's Last seen), a reading counts as given no later than that time. A last-seen time only ever makes a reading older: it never keeps one shown. This applies to every house, whatever the setting above.
