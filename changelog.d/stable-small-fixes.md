# Small fixes for the stable

### Changed
- **"Help improve PadSpan" now also counts whether a scan's guessed furniture held.** For each box "Place the scan's guess" puts in the 3D house from a DXF scan: that it was saved, and whether you later changed its kind or size, or removed it, while it was still as guessed. Only when the report is on, and counts only: never where, what kind or what size. A placed box keeps its guess in the 3D file to be compared with; a copy of it doesn't.

### Fixed
- **No MQTT warning at every start in a Home Assistant without MQTT.** With MQTT publishing, the ESPresense feed or the Tasmota feed switched on and no MQTT set up, PadSpan loaded Home Assistant's MQTT code on its event loop, and Home Assistant logged "Detected blocking call to listdir ... by integration 'mqtt'" each time it started. PadSpan now looks whether MQTT is set up before it touches it. Where MQTT is set up, publishing and the feeds work as before.
