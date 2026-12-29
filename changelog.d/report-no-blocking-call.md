# No blocking call when the usage report is built

### Fixed
- **PadSpan no longer makes Home Assistant log "Detected blocking call … please create a bug report" when it builds the usage report.** Since 0.38.382, the first report built after a start (the daily send, or the report's Preview in Settings) read the list of PadSpan's own files while Home Assistant was busy with everything else, and Home Assistant flagged it in the log. The list is now read when Home Assistant loads PadSpan, where that is allowed. The report itself is the same.
- **Stopping an RSSI capture (Health, an opt-in tool) no longer risks the same log line.** When a capture stopped, PadSpan looked through its folder for old files to tidy away while Home Assistant was busy with everything else. It now does that in the background, as its other file work already did.
