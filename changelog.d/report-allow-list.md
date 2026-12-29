# The usage report sends only what is on its list

### Changed
- **The opt-in usage report checks every field against one list.** Before, the check before a send looked only for values shaped like an address, a key or an email. A new field holding a room or a person's name would have gone. Now every field the report may carry, at every level, is on one list with what it may hold: a count, a yes or no, or a word from a fixed list. Anything else is left out of the report, the smallest part each time, and the rest is sent. **Preview what would be sent** shows the report as it would go and says how many parts were left out. **Diagnostics** shows an administrator which ones, never what they held. The old check for addresses and keys stays too, and it also leaves out what it finds.
- **A few values read from settings are left out if they are not on the list.** A Showcase preset or a setting saved by an old version with a word PadSpan no longer uses (such as a removed Automorph style) is left out of the report. An unknown kind of device or light override is counted as "other".

### Fixed
- **A report word that was never registered is no longer lost without a trace.** It is still never counted or sent. It now shows under **Diagnostics** as a quietly handled error, with the word, so it can be fixed.
