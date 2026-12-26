# Phone keys: follow-ups

### Changed
- **A phone saved from the iPhone key reader for a person, before the phone is heard, now waits in a file of its own** (`.storage/padspan_ha.key_reader_pending`), not in PadSpan's settings, which hold no phone key for this any more. It moves by itself at the first start after the update, and nothing is lost; the person still gets the phone's tracker once PadSpan makes it. A Factory Reset empties it, as it emptied the setting. Going back to 0.38.378 afterwards: 0.38.378 does not read that file, so a phone first heard while it runs does not give its person the tracker then; the next update gives it at its first start, if the person still carries the phone.

### Fixed
- **The `padspan_room_change` event no longer names a phone by its key.** A phone whose only name was its key (an ESPresense phone with no alias, or a held move sent later) is named by its PadSpan ID in the event's `label`, as its alert, entities and tag id are; a named phone keeps its name. `padspan_device_arrived` and `padspan_device_departed` follow the same rule.
- **On Home Assistant 2026.11 and later, PadSpan's check that a save reached the disk reads the file back again.** Home Assistant 2026.11 writes its files a new way, and since then the check only saw that the write returned. Now it compares the file with what was written, as on 2025.12 to 2026.10. Before 2025.12 it checks, as before, that the write returned.
- **A phone's key stays out of what someone who is not an administrator is sent, on Home Assistant versions still to come.** If a later Home Assistant sends PadSpan's answers some other way, that answer is not sent, rather than sent with the key in it.
