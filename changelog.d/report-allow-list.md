# The usage report sends only what is on its list

### Changed
- **The opt-in usage report checks every field against one list.** Before, the check before a send refused only values that looked like an address, a key or an email. A new field holding a room or a person's name would have gone. Now every field the report may carry, at every level, is on one list with what it may hold: a count, a yes or no, or a word from a fixed list. A report with anything else in it is refused before it is sent, and **Preview what would be sent** says why. The old check stays too. What your house sends does not change.
- **A few values read from settings are left out if they are not on the list.** A Showcase preset or a setting saved by an old version with a word PadSpan no longer uses (such as a removed Automorph style) is left out of the report, not sent and not a reason to refuse it. An unknown kind of device or light override is counted as "other".

### Fixed
- **A report word that was never registered is no longer lost without a trace.** It is still never counted or sent. It now shows under **Diagnostics** as a quietly handled error, with the word, so it can be fixed.
