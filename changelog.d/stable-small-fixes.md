# Small fixes for the stable

### Fixed
- **No MQTT warning at every start in a Home Assistant without MQTT.** With MQTT publishing, the ESPresense feed or the Tasmota feed switched on and no MQTT set up, PadSpan loaded Home Assistant's MQTT code on its event loop, and Home Assistant logged "Detected blocking call to listdir ... by integration 'mqtt'" each time it started. PadSpan now looks whether MQTT is set up before it touches it. Where MQTT is set up, publishing and the feeds work as before.
