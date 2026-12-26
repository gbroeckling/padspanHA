# An alert no longer names a phone by its key

### Fixed
- **An alert no longer names a phone by its key.** A phone with no name of its own (an ESPresense phone without an alias) was named in a Follow alert's title and message by its secret Bluetooth key; it is now named by its PadSpan ID, as its link already was, and a new device in Home Assistant is never named by a key.
